"""
Reading and changing OBS's own config files: the active profile (basic.ini),
the WebSocket server config, and scene collections.

OBS keeps these settings in memory while it runs and can write them back over
our changes, so anything that edits a file here expects OBS to be closed.
"""

import json
import os
import secrets
import shutil
import string
import time

import obs_ws

OBS_CONFIG_DIR = os.path.join(os.getenv("APPDATA", ""), "obs-studio")
BACKUP_SUFFIX = ".ultra-replay-buffer.bak"

MAX_REPLAY_SECONDS = 21600  # OBS's own limit (6 hours)


# -------------------------------
# Locating OBS files
# -------------------------------
def detect_obs_exe():
    for path in (r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
                 r"C:\Program Files (x86)\obs-studio\bin\64bit\obs64.exe"):
        if os.path.exists(path):
            return path
    return None


def read_obs_ini_value(key):
    """Read a value from OBS's user.ini (OBS 31+) or global.ini (older OBS)"""
    for name in ("user.ini", "global.ini"):
        try:
            with open(os.path.join(OBS_CONFIG_DIR, name), "r", encoding="utf-8-sig") as f:
                for line in f:
                    k, sep, value = line.strip().partition("=")
                    if sep and k == key:
                        return value
        except OSError:
            pass
    return None


def current_profile_ini():
    """Path to the active OBS profile's basic.ini, or None"""
    profiles_dir = os.path.join(OBS_CONFIG_DIR, "basic", "profiles")
    for key in ("ProfileDir", "Profile"):
        name = read_obs_ini_value(key)
        if name and os.path.exists(os.path.join(profiles_dir, name, "basic.ini")):
            return os.path.join(profiles_dir, name, "basic.ini")
    if os.path.isdir(profiles_dir):
        for name in os.listdir(profiles_dir):
            path = os.path.join(profiles_dir, name, "basic.ini")
            if os.path.exists(path):
                return path
    return None


# -------------------------------
# INI editing that keeps the file's BOM, line endings and other lines intact
# -------------------------------
def _read_ini_lines(path):
    """Return (lines with line endings, had_bom)"""
    with open(path, "rb") as f:
        raw = f.read()
    return raw.decode("utf-8-sig").splitlines(keepends=True), raw.startswith(b"\xef\xbb\xbf")


def _ini_get(lines, section, key):
    current = None
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            current = s[1:-1]
        elif current == section:
            k, sep, value = s.partition("=")
            if sep and k == key:
                return value
    return None


def _ini_set(lines, section, key, value, newline):
    entry = f"{key}={value}{newline}"
    start = next((i for i, l in enumerate(lines) if l.strip() == f"[{section}]"), None)
    if start is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        lines += [f"[{section}]{newline}", entry]
        return
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    for i in range(start + 1, end):
        if lines[i].strip().partition("=")[0] == key:
            lines[i] = entry
            return
    lines.insert(start + 1, entry)


def set_ini_values(path, values):
    """values: {(section, key): value}. Backs the file up first."""
    lines, had_bom = _read_ini_lines(path)
    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    for (section, key), value in values.items():
        _ini_set(lines, section, key, value, newline)
    shutil.copy2(path, path + BACKUP_SUFFIX)
    with open(path, "w", encoding="utf-8-sig" if had_bom else "utf-8", newline="") as f:
        f.writelines(lines)


# -------------------------------
# Replay buffer settings
# -------------------------------
def output_section(lines):
    """OBS keeps separate replay buffer settings for Simple and Advanced output mode"""
    return "AdvOut" if (_ini_get(lines, "Output", "Mode") or "Simple").lower() == "advanced" else "SimpleOutput"


def _int_or(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def read_replay_settings(profile_ini):
    """{'section', 'enabled', 'seconds', 'size_mb', 'bindings'} for the active output mode"""
    lines, _ = _read_ini_lines(profile_ini)
    section = output_section(lines)
    try:
        hotkeys = json.loads(_ini_get(lines, "Hotkeys", "ReplayBuffer") or "{}")
    except ValueError:
        hotkeys = {}
    return {
        "section": section,
        "enabled": (_ini_get(lines, section, "RecRB") or "false").lower() == "true",
        "seconds": _int_or(_ini_get(lines, section, "RecRBTime"), 20),     # OBS defaults
        "size_mb": _int_or(_ini_get(lines, section, "RecRBSize"), 512),
        "bindings": hotkeys.get("ReplayBuffer.Save", []),
    }


def is_replay_buffer_enabled(profile_ini):
    return read_replay_settings(profile_ini)["enabled"]


def enable_replay_buffer(profile_ini):
    section = read_replay_settings(profile_ini)["section"]
    set_ini_values(profile_ini, {(section, "RecRB"): "true"})


def write_replay_settings(profile_ini, seconds=None, size_mb=None, bindings=None):
    """Write any of the given settings to basic.ini (OBS must be closed)"""
    lines, _ = _read_ini_lines(profile_ini)
    section = output_section(lines)
    values = {}
    if seconds is not None:
        values[(section, "RecRBTime")] = str(seconds)
    if size_mb is not None:
        values[(section, "RecRBSize")] = str(size_mb)
    if bindings is not None:
        try:
            hotkeys = json.loads(_ini_get(lines, "Hotkeys", "ReplayBuffer") or "{}")
        except ValueError:
            hotkeys = {}
        hotkeys["ReplayBuffer.Save"] = bindings
        values[("Hotkeys", "ReplayBuffer")] = json.dumps(hotkeys, separators=(",", ":"))
    if values:
        set_ini_values(profile_ini, values)


def apply_replay_settings_live(section, seconds, size_mb, restart_buffer):
    """Change length/size in a running OBS through WebSocket. Raises ConnectionError/RuntimeError.
    OBS reads these when the replay buffer starts, so restart_buffer applies them right away
    (and clears what's currently buffered)."""
    ws = obs_ws.open_connection()
    try:
        for name, value in (("RecRBTime", seconds), ("RecRBSize", size_mb)):
            obs_ws.call(ws, "SetProfileParameter",
                        {"parameterCategory": section, "parameterName": name, "parameterValue": str(value)})
        if restart_buffer and obs_ws.call(ws, "GetReplayBufferStatus").get("outputActive"):
            obs_ws.call(ws, "StopReplayBuffer")
            for _ in range(50):  # stopping takes a moment; wait up to 5s
                if not obs_ws.call(ws, "GetReplayBufferStatus").get("outputActive"):
                    break
                time.sleep(0.1)
            obs_ws.call(ws, "StartReplayBuffer")
    finally:
        ws.close()


def is_replay_buffer_active():
    """True/False from a running OBS, or None if OBS can't be reached"""
    try:
        ws = obs_ws.open_connection()
    except ConnectionError:
        return None
    try:
        return bool(obs_ws.call(ws, "GetReplayBufferStatus").get("outputActive"))
    except (RuntimeError, OSError):
        return None
    finally:
        ws.close()


# -------------------------------
# Hotkeys (OBS stores {"key": "OBS_KEY_S", "control": true, ...})
# -------------------------------
_VK_TO_OBS = {
    0x08: "BACKSPACE", 0x09: "TAB", 0x0D: "RETURN", 0x13: "PAUSE", 0x1B: "ESCAPE", 0x20: "SPACE",
    0x21: "PAGEUP", 0x22: "PAGEDOWN", 0x23: "END", 0x24: "HOME",
    0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN",
    0x2C: "PRINT", 0x2D: "INSERT", 0x2E: "DELETE", 0x91: "SCROLLLOCK",
    0x6A: "NUMASTERISK", 0x6B: "NUMPLUS", 0x6D: "NUMMINUS", 0x6E: "NUMPERIOD", 0x6F: "NUMSLASH",
    0xBA: "SEMICOLON", 0xBB: "EQUAL", 0xBC: "COMMA", 0xBD: "MINUS", 0xBE: "PERIOD", 0xBF: "SLASH",
    0xC0: "QUOTELEFT", 0xDB: "BRACKETLEFT", 0xDC: "BACKSLASH", 0xDD: "BRACKETRIGHT", 0xDE: "APOSTROPHE",
}
_MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
_PRETTY_KEYS = {
    "PAGEUP": "Page Up", "PAGEDOWN": "Page Down", "SCROLLLOCK": "Scroll Lock", "BACKSPACE": "Backspace",
    "RETURN": "Enter", "ESCAPE": "Esc", "PRINT": "Print Screen", "QUOTELEFT": "`", "MINUS": "-", "EQUAL": "=",
    "COMMA": ",", "PERIOD": ".", "SLASH": "/", "BACKSLASH": "\\", "SEMICOLON": ";", "APOSTROPHE": "'",
    "BRACKETLEFT": "[", "BRACKETRIGHT": "]", "NUMASTERISK": "Num *", "NUMPLUS": "Num +", "NUMMINUS": "Num -",
    "NUMPERIOD": "Num .", "NUMSLASH": "Num /",
}
_MODIFIERS = (("control", "Ctrl"), ("alt", "Alt"), ("shift", "Shift"), ("command", "Win"))


def obs_key_from_vk(vk):
    """Windows virtual-key code -> OBS key name; None for modifiers/unsupported keys"""
    if vk in _MODIFIER_VKS:
        return None
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return "OBS_KEY_" + chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"OBS_KEY_NUM{vk - 0x60}"
    if 0x70 <= vk <= 0x87:
        return f"OBS_KEY_F{vk - 0x6F}"
    name = _VK_TO_OBS.get(vk)
    return "OBS_KEY_" + name if name else None


def describe_binding(binding):
    """{'key': 'OBS_KEY_S', 'control': True, 'shift': True} -> 'Ctrl+Shift+S'"""
    parts = [label for flag, label in _MODIFIERS if binding.get(flag)]
    key = binding.get("key", "").removeprefix("OBS_KEY_")
    if key in _PRETTY_KEYS:
        key = _PRETTY_KEYS[key]
    elif key.startswith("NUM") and len(key) > 3:
        key = "Num " + key[3:].capitalize()
    elif len(key) > 1 and not (key[0] == "F" and key[1:].isdigit()):
        key = key.capitalize()
    return "+".join(parts + [key or "?"])


# -------------------------------
# WebSocket server config
# -------------------------------
def is_websocket_ready():
    cfg = obs_ws.read_obs_config()
    return bool(cfg and cfg["enabled"])


def enable_websocket():
    """Turn on OBS's WebSocket server (with a password). OBS must be closed (it overwrites the file)."""
    path = obs_ws.CONFIG_FILE
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        shutil.copy2(path, path + BACKUP_SUFFIX)
    except FileNotFoundError:
        cfg = {}
    except ValueError:
        shutil.copy2(path, path + BACKUP_SUFFIX)
        cfg = {}

    cfg.setdefault("alerts_enabled", False)
    cfg.setdefault("server_port", 4455)
    cfg.setdefault("auth_required", True)
    if cfg["auth_required"] and not cfg.get("server_password"):
        alphabet = string.ascii_letters + string.digits
        cfg["server_password"] = "".join(secrets.choice(alphabet) for _ in range(16))
    cfg["first_load"] = False  # stops OBS from generating its own password over ours
    cfg["server_enabled"] = True

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def websocket_status():
    """(text, color) describing whether OBS's WebSocket server is usable"""
    cfg = obs_ws.read_obs_config()
    if cfg is None:
        return "OBS WebSocket: not found (needs OBS 28 or newer)", "red"
    if not cfg["enabled"]:
        return "OBS WebSocket: off — press Auto-Setup to turn it on", "red"
    return f"OBS WebSocket: on (port {cfg['port']})", "green"


# -------------------------------
# Scenes
# -------------------------------
REPLAY_SCENE = "Replay Capture"
GAME_SOURCE = "Replay - Game (any fullscreen)"
DISPLAY_SOURCE = "Replay - Display"
# Bottom to top: OBS puts each new source above the previous one. Game Capture is
# transparent until a fullscreen game is hooked, so the display shows through until then.
_REPLAY_SOURCES = (
    (DISPLAY_SOURCE, "monitor_capture", {}),
    (GAME_SOURCE, "game_capture", {"capture_mode": "any_fullscreen"}),
)


def create_replay_scene():
    """Create the 'Replay Capture' scene in a running OBS and switch to it.
    Returns True if created, False if it already existed. Raises ConnectionError/RuntimeError."""
    ws = obs_ws.open_connection()
    try:
        scenes = {s["sceneName"] for s in obs_ws.call(ws, "GetSceneList").get("scenes", [])}
        created = REPLAY_SCENE not in scenes
        if created:
            # Check everything first so a failure doesn't leave a half-built scene behind
            kinds = set(obs_ws.call(ws, "GetInputKindList", {"unversioned": True}).get("inputKinds", []))
            missing = [kind for _, kind, _ in _REPLAY_SOURCES if kind not in kinds]
            if missing:
                raise RuntimeError(f"this OBS has no {', '.join(missing)} source")
            existing = {i["inputName"] for i in obs_ws.call(ws, "GetInputList").get("inputs", [])}

            obs_ws.call(ws, "CreateScene", {"sceneName": REPLAY_SCENE})
            for name, kind, settings in _REPLAY_SOURCES:
                if name in existing:  # source names are global in OBS: reuse it
                    obs_ws.call(ws, "CreateSceneItem", {"sceneName": REPLAY_SCENE, "sourceName": name})
                else:
                    obs_ws.call(ws, "CreateInput", {"sceneName": REPLAY_SCENE, "inputName": name, "inputKind": kind,
                                                    "inputSettings": settings, "sceneItemEnabled": True})
        obs_ws.call(ws, "SetCurrentProgramScene", {"sceneName": REPLAY_SCENE})
        return created
    finally:
        ws.close()


def get_obs_scenes():
    scenes_dir = os.path.join(OBS_CONFIG_DIR, "basic", "scenes")
    if not os.path.isdir(scenes_dir):
        return []
    collection_file = read_obs_ini_value("SceneCollectionFile")
    if not collection_file:
        collection = read_obs_ini_value("SceneCollection")
        collection_file = f"{collection}.json" if collection else None
    scene_file = os.path.join(scenes_dir, collection_file) if collection_file else None
    if not scene_file or not os.path.exists(scene_file):
        scene_file = next((os.path.join(scenes_dir, f) for f in os.listdir(scenes_dir) if f.endswith(".json")), None)
    if not scene_file:
        return []
    try:
        with open(scene_file, "r", encoding="utf-8") as f:
            sources = json.load(f).get("sources", [])
    except (OSError, ValueError):
        return []
    return [s["name"] for s in sources
            if s.get("name") and (s.get("id") == "scene" or s.get("versioned_id", "").startswith("scene"))]
