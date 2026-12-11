"""Repository entry point for safe uninstall, even if the package was removed."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from liquidbiopsy_agent.install_lifecycle import main

if __name__ == '__main__':
    raise SystemExit(main())
