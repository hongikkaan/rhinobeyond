"""Keep documented structural imports bound to their analysis implementations."""
from importlib import import_module
import sys

__all__ = ("native_structure", "frame_solver", "ec3", "floor_loads", "asset_loads", "design_codes", "structure_study")

for _name in __all__:
    _module = import_module(f"rhinobeyond.analysis.{_name}")
    globals()[_name] = _module
    sys.modules[f"{__name__}.{_name}"] = _module
