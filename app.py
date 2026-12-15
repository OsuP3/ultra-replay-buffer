"""
Ultra-Replay-Buffer (development entry point)
Run without arguments: Settings GUI
Run with --service:    Background replay buffer service
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

if __name__ == "__main__":
    if "--service" in sys.argv:
        from service import run_service
        run_service()
    else:
        from settings_gui import run_gui
        run_gui()
