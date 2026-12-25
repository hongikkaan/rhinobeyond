"""Route the checkout-only runtime imports to their canonical source."""
from pathlib import Path

__path__[:] = [str(Path(__file__).resolve().parents[2] / "runtime")]
