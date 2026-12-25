"""Keep the published Codex launch command working."""
from pathlib import Path
from runpy import run_path
import sys


if __name__ == "__main__":
    entry = Path(__file__).resolve().parents[1] / "runtime/beyond/codex_host.py"
    sys.path.insert(0, str(entry.parent))
    run_path(str(entry), run_name="__main__")
