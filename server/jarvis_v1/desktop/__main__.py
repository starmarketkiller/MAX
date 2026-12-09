"""Open the Jarvis window without asking the user to type a command."""
from __future__ import annotations

import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from jarvis_v1.desktop.window import main

if __name__ == "__main__":
    main()
