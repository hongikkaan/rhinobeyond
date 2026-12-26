"""Plan containment and area for a single floor perimeter."""

from itertools import combinations
import math

from shapely import Point, Polygon, box

from .inputs import number


XY_TOLERANCE_MM = 1.0
Z_TOLERANCE_MM = 1.0
MM_PER_M = 1000
MAX_VERTICES = 1024


def floor_footprint(bounds, polygon):
    if polygon is not None:
        if not 3 <= len(polygon) <= MAX_VERTICES:
            raise ValueError(f"plate_polygon_mm requires 3..{MAX_VERTICES} vertices.")
        points = []
        for index, point in enumerate(polygon):
            if len(point) != 2:
                raise ValueError(f"plate_polygon_mm[{index}] must contain x and y.")
            points.append(tuple(number(value, f"plate_polygon_mm[{index}]") for value in point))
        if points[0] == points[-1]:
            points.pop()
        if len(set(points)) != len(points) or len(points) < 3:
            raise ValueError("plate_polygon_mm requires distinct perimeter vertices except for closure.")
        return _footprint(Polygon(points), "polygon")

    if bounds is None or len(bounds) != 4:
        raise ValueError("Provide plate_polygon_mm or plate_bounds_mm [min_x, min_y, max_x, max_y].")
    x0, y0, x1, y1 = (number(value, f"plate_bounds_mm[{index}]")
                     for index, value in enumerate(bounds))
    return _footprint(box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), "bounds")


def _footprint(shape, source):
    area = number(shape.area / MM_PER_M**2, "floor footprint area")
    if area <= 0 or not shape.is_valid:
        raise ValueError("Floor footprint must be a simple outline with a nonzero area.")
    # A concave or rotated outline can have a shorter diagonal than its bounding box.
    diagonal = max(math.dist(a, b) for a, b in combinations(shape.convex_hull.exterior.coords[:-1], 2))
    return shape, source, area, number(diagonal / MM_PER_M, "floor footprint diagonal")


def contains(footprint, x_mm, y_mm):
    return footprint.distance(Point(x_mm, y_mm)) <= XY_TOLERANCE_MM
