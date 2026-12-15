"""
Minimal OBS WebSocket (v5 protocol) client: one connection for events and
requests, reconnecting automatically. Protocol reference:
https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md
"""

import base64
import hashlib
import itertools
import json
import logging
import os
import threading
import time

import websocket

CONFIG_FILE = os.path.join(os.getenv("APPDATA", ""), "obs-studio", "plugin_config", "obs-websocket", "config.json")
RETRY_SECONDS = 3

# Opcodes
OP_HELLO, OP_IDENTIFY, OP_IDENTIFIED, OP_EVENT, OP_REQUEST, OP_RESPONSE = 0, 1, 2, 5, 6, 7
# Event subscription bits
SUB_GENERAL, SUB_OUTPUTS = 1 << 0, 1 << 6

logger = logging.getLogger("ultra-replay-buffer")


def read_obs_config():
    """Read OBS's own WebSocket settings: {'enabled', 'port', 'password'} or None"""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None
    return {
        "enabled": bool(cfg.get("server_enabled")),
        "port": int(cfg.get("server_port", 4455)),
        "password": cfg.get("server_password", "") if cfg.get("auth_required", True) else "",
    }


def _b64_sha256(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def open_connection(event_subscriptions=0):
    """Connect and authenticate using OBS's own WebSocket settings. Raises ConnectionError."""
    cfg = read_obs_config()
    if cfg is None:
        raise ConnectionError("OBS WebSocket config not found (is OBS 28+ installed?)")
    if not cfg["enabled"]:
        raise ConnectionError("OBS WebSocket server is disabled (OBS: Tools > WebSocket Server Settings)")

    try:
        ws = websocket.create_connection(f"ws://127.0.0.1:{cfg['port']}", timeout=5)
    except OSError as e:
        raise ConnectionError(f"Could not reach OBS ({e})") from e
    try:
        hello = json.loads(ws.recv())["d"]
        identify = {"rpcVersion": 1, "eventSubscriptions": event_subscriptions}
        auth = hello.get("authentication")
        if auth:
            secret = _b64_sha256(cfg["password"] + auth["salt"])
            identify["authentication"] = _b64_sha256(secret + auth["challenge"])
        ws.send(json.dumps({"op": OP_IDENTIFY, "d": identify}))
        try:
            reply = json.loads(ws.recv())
        except (websocket.WebSocketConnectionClosedException, ValueError):
            # OBS closes the socket (empty read) when authentication fails
            raise ConnectionError("OBS rejected the connection (wrong WebSocket password?)")
        if reply.get("op") != OP_IDENTIFIED:
            raise ConnectionError(f"Unexpected reply while connecting: {reply}")
    except BaseException:
        ws.close()
        raise
    return ws


def call(ws, request_type, request_data=None):
    """Send one request on a connection from open_connection() and return its responseData.
    Raises RuntimeError if OBS reports a failure."""
    request_id = f"call-{time.monotonic_ns()}"
    payload = {"requestType": request_type, "requestId": request_id}
    if request_data:
        payload["requestData"] = request_data
    ws.send(json.dumps({"op": OP_REQUEST, "d": payload}))
    while True:
        msg = json.loads(ws.recv())
        data = msg.get("d") or {}
        if msg.get("op") == OP_RESPONSE and data.get("requestId") == request_id:
            break
    status = data.get("requestStatus", {})
    if not status.get("result"):
        raise RuntimeError(f"{request_type} failed: {status.get('comment') or status.get('code')}")
    return data.get("responseData") or {}


class ObsWebSocket:
    def __init__(self, on_event, on_connect=None):
        self.on_event = on_event        # called as on_event(event_type, event_data) on the socket thread
        self.on_connect = on_connect    # called on its own thread after each (re)connect
        self.ws = None
        self.pending = {}
        self.pending_lock = threading.Lock()
        self.ids = itertools.count(1)

    @property
    def connected(self):
        return self.ws is not None

    def _connect(self):
        ws = open_connection(SUB_GENERAL | SUB_OUTPUTS)
        ws.settimeout(None)
        return ws

    def run_forever(self):
        """Connect, dispatch messages, and reconnect whenever OBS goes away"""
        last_error = None
        while True:
            try:
                ws = self._connect()
            except Exception as e:
                if str(e) != last_error:  # log each distinct problem once, not every retry
                    logger.info(f"Waiting for OBS WebSocket: {e}")
                    last_error = str(e)
                time.sleep(RETRY_SECONDS)
                continue

            last_error = None
            self.ws = ws
            logger.info("Connected to OBS WebSocket")
            if self.on_connect:
                threading.Thread(target=self.on_connect, daemon=True).start()
            try:
                while True:
                    msg = json.loads(ws.recv())
                    op, data = msg.get("op"), msg.get("d") or {}
                    if op == OP_EVENT:
                        try:
                            self.on_event(data.get("eventType"), data.get("eventData") or {})
                        except Exception:
                            logger.exception("Event handler failed")
                    elif op == OP_RESPONSE:
                        with self.pending_lock:
                            slot = self.pending.pop(data.get("requestId"), None)
                        if slot:
                            slot["response"] = data
                            slot["done"].set()
            except (websocket.WebSocketException, OSError, ValueError):
                logger.info("Disconnected from OBS WebSocket")
            finally:
                self.ws = None
                ws.close()
                with self.pending_lock:
                    for slot in self.pending.values():
                        slot["done"].set()
                    self.pending.clear()
            time.sleep(RETRY_SECONDS)

    def request(self, request_type, request_data=None, timeout=3.0):
        """Send a request and wait for OBS's reply. Returns responseData dict, or None on failure."""
        ws = self.ws
        if ws is None:
            return None
        request_id = str(next(self.ids))
        slot = {"done": threading.Event(), "response": None}
        with self.pending_lock:
            self.pending[request_id] = slot
        payload = {"requestType": request_type, "requestId": request_id}
        if request_data:
            payload["requestData"] = request_data
        try:
            ws.send(json.dumps({"op": OP_REQUEST, "d": payload}))
        except (websocket.WebSocketException, OSError):
            slot["done"].set()
        if not slot["done"].wait(timeout):
            logger.warning(f"OBS did not answer {request_type} in time")
        with self.pending_lock:
            self.pending.pop(request_id, None)

        response = slot["response"]
        if not response:
            return None
        status = response.get("requestStatus", {})
        if not status.get("result"):
            logger.warning(f"{request_type} failed: {status.get('comment') or status.get('code')}")
            return None
        return response.get("responseData") or {}
