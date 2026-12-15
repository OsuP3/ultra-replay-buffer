I was tired of some issues with other instant replay software so I created this to add some features to OBS replay buffer.

This includes: Notification noise and/or Notification popup on replay save. You may also click the popup to instantly play the clip. I wanted this to open automatically on login, so when the startup is enabled it also opens OBS with replay buffer and ignore shutdown warning. To automatically run the script on startup, select the option in the installer or in the executable.

## Features
- **Popup and/or sound when a replay is saved.** Click the popup to play the clip. It works however you save: OBS hotkey, the OBS button, a Stream Deck...
- **Starts with Windows.** Opens OBS (minimized to the tray) and turns the replay buffer on.
- **Clean shutdown.** Stops the replay buffer when Windows shuts down, so OBS doesn't hold up the shutdown with a "still recording" warning.
- **Edit OBS's replay settings from the app:** replay length, max size and the save shortcut.
- **Replay Capture scene.** One click sets up a scene that records whatever game you have fullscreen, and your screen when no game is open.

## Setup
1. Install with `OBS_Ultra_Replay_Buffer_Setup.exe` (tick "Run on Windows startup" if you want it at login).
2. Open **OBS Ultra Replay Buffer**. On first run, accept **Auto-Setup**: it finds OBS, turns on OBS's replay buffer and WebSocket server if they're off (it asks you to close OBS for that), and offers to add the Replay Capture scene.
3. Pick your popup/sound preferences and press **Start**.

## The settings window
- **Start/Stop, Restart, Refresh** control the background service. **Include OBS** also closes OBS on Stop/Restart. **Run on Startup** starts the service at login.
- **App Settings tab:** notification sound file, sound on/off, popup on/off, OBS path, OBS launch arguments and the scene OBS starts on.
- **OBS Replay Buffer tab:** OBS's own replay buffer settings for the active profile.
  - Replay length and max size can be changed while OBS is open. OBS uses them the next time the replay buffer starts (you're offered to restart it right away, which clears what's currently buffered).
  - The save shortcut can only be changed while OBS is closed (OBS reads shortcuts at startup).
  - **Open OBS** brings OBS up from the tray, or starts it. **Add Replay Scene** creates the Replay Capture scene.
- **Auto-Setup** can be run again any time. Before changing an OBS file the app keeps a copy next to it ending in `.ultra-replay-buffer.bak`.

## OBS WebSocket
The app talks to OBS through OBS's built-in WebSocket server (OBS 28+). Auto-Setup turns it on; to do it by hand: OBS > Tools > WebSocket Server Settings > tick "Enable WebSocket server". The app reads the port and password from OBS's own config, so there is nothing to type in.

## Replay Capture scene
A scene with two sources:
- **Replay - Game (any fullscreen)**: Game Capture set to "Capture any fullscreen application". It picks up whatever game is fullscreen.
- **Replay - Display**: Display Capture underneath, shown whenever no game is hooked.

Game Capture only records the game, so Discord messages, Windows notifications and this app's own popup don't end up in your clips. With several monitors, check that the Display Capture shows the right one.

## Popups in fullscreen games
The popup shows over borderless / "Fullscreen Windowed" games and never takes focus from the game. Games in **exclusive fullscreen** can't be drawn over by any normal window (overlays like Discord's inject into the game for that). For those games, switch the game to Fullscreen Windowed / borderless, or turn on the **sound** notification. Example: CS2 Settings > Video > Display Mode > Fullscreen Windowed.

## Requirements
- Windows 10/11, OBS 28 or newer.
- Shutdown handling on OBS 32+ is still being tested. [OBS 31.1.2](https://github.com/obsproject/obs-studio/releases/tag/31.1.2) with `--disable-shutdown-check` in the OBS args is known to work.

## Files
- Settings and log: `%LOCALAPPDATA%\OBS-Ultra-Replay-Buffer\` (`settings.txt`, `ultra-replay-buffer.log`). Uninstalling keeps them.
- If something doesn't work, the log usually says why (e.g. "Waiting for OBS WebSocket: ...").

## Build
1. `pip install -r requirements.txt` (tkinter and winsound come with Python; PyInstaller is installed by the build script)
2. `python .\src\build.py` builds the exes into `dist\`. If the app (or OBS started by it) is running from `dist\`, the old files are moved aside and cleaned up on a later build.
3. `ISCC .\installer\installer.iss` builds the installer into `installer_output\` (needs [Inno Setup](https://jrsoftware.org/isdl.php)).
- To share without the installer, zip the whole `dist\` folder: the `_internal_*` folders are required.
- Clean up with `python .\src\build.py clean`.

## Development
- `python app.py` runs the settings window.
- `python app.py --service` runs the background service.
- Code is in `src\`: `service.py` (background service), `settings_gui.py` + `obs_tab.py` (settings window), `obs_ws.py` (OBS WebSocket client), `obs_profile.py` (reading/changing OBS's config files), `toast.py` (popup), `shutdown_hook.py`, `common.py` (shared paths/settings/process helpers), `build.py`.
