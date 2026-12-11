"""Repository entry point for explicit application updates."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from liquidbiopsy_agent.update import main

if __name__ == '__main__':
    raise SystemExit(main())
