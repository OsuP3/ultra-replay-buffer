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
        if os.path.exists(folder):
            print(f"Removing {folder}")
            shutil.rmtree(folder)
    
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
    settings_example = os.path.join(ROOT_DIR, "settings.example.txt")
    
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
        "--add-data", f"{settings_example};.",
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
    print("Zip the contents of the 'dist' folder.")
    print("\nUsers should:")
    print("  1. Extract to a folder")
    print("  2. Double-click OBS-Ultra-Replay-Buffer.exe to configure")
    print("  3. Click 'Start' or enable 'Run on Startup'")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        clean()
        print("Cleaned build artifacts")
    else:
        build()
