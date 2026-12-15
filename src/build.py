"""
Build script for OBS Ultra Replay Buffer
Creates two executables: GUI and Service

Usage:
    python build.py       - Build both executables
    python build.py clean - Remove build artifacts
"""

import subprocess
import sys
import os
import shutil
import glob
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))  # src/
ROOT_DIR = os.path.dirname(SCRIPT_DIR)                   # project root
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
DIST_DIR = os.path.join(ROOT_DIR, "dist")
BUILD_DIR = os.path.join(ROOT_DIR, "build")

def install_pyinstaller():
    """Install PyInstaller if not present"""
    try:
        import PyInstaller
        print("PyInstaller already installed")
    except ImportError:
        print("Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

def clean():
    """Clean previous build artifacts"""
    for folder in [DIST_DIR, BUILD_DIR]:
        # Leftovers from earlier builds whose files were in use at the time
        for old in glob.glob(folder + ".old-*"):
            shutil.rmtree(old, ignore_errors=True)
        if not os.path.exists(folder):
            continue
        print(f"Removing {folder}")
        # Windows won't delete files a running program has loaded (the app, or OBS if the app
        # started it) but will let the folder be renamed. Move it aside first, so the new
        # build always starts from an empty folder instead of a half-deleted one.
        doomed = f"{folder}.old-{int(time.time())}"
        try:
            os.rename(folder, doomed)
        except PermissionError:
            sys.exit(f"\nCan't replace {folder}: it is in use. Close the app and build again.")
        shutil.rmtree(doomed, ignore_errors=True)
        if os.path.exists(doomed):
            print(f"  Some files are still in use; {os.path.basename(doomed)} will be removed on a later build.")
    
    # Remove spec files from both src/ and root
    for search_dir in [SCRIPT_DIR, ROOT_DIR]:
        for f in os.listdir(search_dir):
            if f.endswith(".spec"):
                os.remove(os.path.join(search_dir, f))

def _build_onedir(name, contents_dir, extra_args):
    """Build one exe in onedir mode and flatten its output into DIST_DIR"""
    staging = os.path.join(BUILD_DIR, "staging")
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller",
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--name", name,
        "--icon", "NONE",
        "--contents-directory", contents_dir,
        "--distpath", staging,
        "--workpath", BUILD_DIR,
        "--specpath", ROOT_DIR,
        *extra_args,
    ], cwd=ROOT_DIR)

    # PyInstaller writes dist/<name>/{<name>.exe, <contents_dir>/}; move both up
    os.makedirs(DIST_DIR, exist_ok=True)
    out_dir = os.path.join(staging, name)
    for entry in os.listdir(out_dir):
        shutil.move(os.path.join(out_dir, entry), os.path.join(DIST_DIR, entry))
    shutil.rmtree(staging)

def build():
    """Build both executables"""
    install_pyinstaller()
    clean()

    notification_wav = os.path.join(ASSETS_DIR, "notification.wav")
    
    # Both exes are built in --onedir mode. --onefile unpacks itself into a
    # %TEMP%\_MEIxxxx folder on every launch and deletes it on exit; when
    # Windows shuts down while the app is running, that cleanup fails and
    # PyInstaller shows a "Failed to remove temporary directory" box that
    # blocks the shutdown. Onedir runs straight from the install folder.
    # Each exe gets its own contents folder so both can sit side by side.

    # Build GUI exe
    print("\n=== Building Settings GUI ===")
    _build_onedir("OBS-Ultra-Replay-Buffer", "_internal_gui", [
        "--add-data", f"{notification_wav};.",
        os.path.join(SCRIPT_DIR, "settings_gui.py"),
    ])

    # Build Service exe
    print("\n=== Building Service ===")
    _build_onedir("OBS-Ultra-Replay-Buffer-Service", "_internal_service", [
        "--add-data", f"{notification_wav};.",
        os.path.join(SCRIPT_DIR, "service.py"),
    ])
    
    # Copy additional files to dist
    print("\n=== Copying additional files ===")
    shutil.copy(
        os.path.join(ASSETS_DIR, "notification.wav"),
        os.path.join(DIST_DIR, "notification.wav")
    )
    shutil.copy(
        os.path.join(ROOT_DIR, "settings.example.txt"),
        os.path.join(DIST_DIR, "settings.example.txt")
    )
    shutil.copy(
        os.path.join(ROOT_DIR, "README.md"),
        os.path.join(DIST_DIR, "README.md")
    )
    
    print("\n" + "="*50)
    print("BUILD COMPLETE!")
    print("="*50)
    print(f"\nOutput files in: {DIST_DIR}")
    print("\nFiles created:")
    for f in os.listdir(DIST_DIR):
        fpath = os.path.join(DIST_DIR, f)
        if os.path.isdir(fpath):
            print(f"  - {f}/")
            continue
        size = os.path.getsize(fpath)
        if size > 1024*1024:
            print(f"  - {f} ({size / 1024 / 1024:.1f} MB)")
        else:
            print(f"  - {f} ({size / 1024:.1f} KB)")
    
    print("\n" + "-"*50)
    print("DISTRIBUTION INSTRUCTIONS:")
    print("-"*50)
    print("Build the installer:  ISCC installer\\installer.iss   (output in installer_output\\)")
    print("Or zip the whole 'dist' folder (the _internal_* folders are required).")
    print("\nUsers should:")
    print("  1. Install (or extract) and open OBS-Ultra-Replay-Buffer.exe")
    print("  2. Accept Auto-Setup (turns on OBS's replay buffer and WebSocket server)")
    print("  3. Click 'Start' and tick 'Run on Startup'")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        clean()
        print("Cleaned build artifacts")
    else:
        build()
