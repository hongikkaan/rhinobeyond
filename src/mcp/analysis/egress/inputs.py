"""Domain validation before the existing preliminary egress calculation."""
import math
from numbers import Real


def number(value, label, minimum=None):
    try:
        finite = math.isfinite(value)
    except (TypeError, ValueError, OverflowError):
        finite = False
    if isinstance(value, bool) or not isinstance(value, Real) or not finite:
        raise ValueError(f"{label} must be a finite number.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}.")
    return value


def validate_inputs(exits, stories, net_area, distances, dead_end, no_dead_end):
    number(stories, "stories", 1)
    if int(stories) != stories:
        raise ValueError("stories must be an integer.")
    number(net_area, "net_area_m2", 0)
    number(dead_end, "dead_end_m", 0)
    if no_dead_end and dead_end > 0:
        raise ValueError("Use either no_dead_end or a positive measured dead_end_m.")
    for i, value in enumerate(distances):
        number(value, f"travel_distances_m[{i}]", 0)
    if not exits:
        raise ValueError("exits must not be empty.")
    for i, exit_ in enumerate(exits):
        number(exit_.get("width_mm"), f"exits[{i}].width_mm", 0)
        for axis in ("x_mm", "y_mm", "z_mm"):
            if axis in exit_:
                number(exit_[axis], f"exits[{i}].{axis}")
    number(sum(exit_["width_mm"] for exit_ in exits), "total exit width")


def validate_floor(name, elevation):
    if name is None and elevation is None:
        return
    if not isinstance(name, str) or not name.strip() or elevation is None:
        raise ValueError("Provide floor_name and floor_elevation_mm together.")
    number(elevation, "floor_elevation_mm")
