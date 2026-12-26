"""Egress tool registration using the shared construction library."""
import json
import math

from shapely.errors import GEOSException

from rhinobeyond.tool_response import DocumentConnectionRequired, document_required, error_payload
from rhinobeyond.tool_declarations import public_tool

from .admission import invalid_exits
from .footprint import MM_PER_M, XY_TOLERANCE_MM, Z_TOLERANCE_MM, floor_footprint
from .inputs import validate_floor, validate_inputs


# Allow only a few floating-point steps from geometry and unit conversion.
AREA_ROUNDOFF_STEPS = 8
OCCUPANCIES = (
    "business",
    "assembly_unconcentrated",
    "classroom",
    "residential",
    "mercantile",
    "storage",
)


def _review_status(checks):
    statuses = {check["status"] for check in checks}
    if "fail" in statuses:
        return "fail"
    if "pass" not in statuses:
        return "unreviewed"
    return "partial_pass" if "unreviewed" in statuses else "pass"


def register(mcp, context):
    """Register egress checks with the active construction library."""
    @public_tool(mcp, "analysis_05-check_egress", errors=True)
    def check_egress(
        exits: list[dict],
        plate_bounds_mm: list[float] | None = None,
        plate_polygon_mm: list[list[float]] | None = None,
        floor_name: str | None = None,
        floor_elevation_mm: float | None = None,
        occupancy: str = "business",
        stories: int = 1,
        sprinklered: bool = True,
        net_area_m2: float = 0.0,
        travel_distances_m: list[float] = [],
        dead_end_m: float = 0.0,
        no_dead_end: bool = False,
    ) -> str:
        rules = context.construction_library.reference.get("egress_rules")
        if not rules:
            return json.dumps(error_payload("egress_rules missing from the construction manifest."))
        try:
            if occupancy not in OCCUPANCIES:
                raise ValueError(
                    f"Unknown occupancy '{occupancy}'. Allowed: {', '.join(OCCUPANCIES)}."
                )
            validate_inputs(exits, stories, net_area_m2, travel_distances_m, dead_end_m, no_dead_end)
            validate_floor(floor_name, floor_elevation_mm)
            footprint, source, gross_m2, diagonal_m = floor_footprint(plate_bounds_mm, plate_polygon_mm)
        except (ValueError, TypeError, OverflowError, GEOSException) as error:
            return json.dumps(error_payload(str(error), error_code="invalid_arguments"))

        geometry = {"footprint_source": source, "gross_area_m2": round(gross_m2, 1),
                    "xy_tolerance_mm": XY_TOLERANCE_MM, "z_tolerance_mm": Z_TOLERANCE_MM}
        if floor_name is not None:
            geometry.update(floor_name=floor_name, floor_elevation_mm=floor_elevation_mm)
        try:
            invalid = invalid_exits(exits, footprint, floor_elevation_mm, context._send_and_receive)
        except DocumentConnectionRequired:
            return json.dumps(document_required())
        if invalid:
            error = error_payload("One or more inputs are not valid exits for this floor.", error_code="invalid_exits")
            return json.dumps({**error, **geometry, "invalid_exits": invalid})

        if net_area_m2 - float(gross_m2) > AREA_ROUNDOFF_STEPS * math.ulp(gross_m2):
            error = error_payload(f"net_area_m2 ({net_area_m2:g}) exceeds the floor footprint area ({gross_m2:g} m²).",
                                  error_code="net_area_exceeds_footprint")
            return json.dumps({**error, **geometry})
        area_m2 = net_area_m2 if net_area_m2 > 0 else gross_m2

        factors = rules["occupant_load_m2_per_person"]
        if occupancy not in factors:
            return json.dumps(error_payload(f"Unknown occupancy '{occupancy}'. "
                                          f"Known: {', '.join(sorted(factors))}"))
        occupant_load = math.ceil(area_m2 / factors[occupancy])

        checks, warnings = [], []

        def add(check, required, provided, passed, basis):
            reason = "The provided value meets the criterion." if passed else "The provided value does not meet the criterion."
            checks.append({"check": check, "required": required, "provided": provided,
                           "passed": bool(passed), "basis": basis, "reason": reason,
                           "status": "pass" if passed else "fail"})

        # 1. number of exits
        exits_required = 4
        for tier in rules["exits_required_by_occupant_load"]:
            cap = tier["max_occupants"]
            if cap is None or occupant_load <= cap:
                exits_required = tier["exits"]
                break
        if stories > 1:
            exits_required = max(exits_required, 2)
        add("exit_count", exits_required, len(exits), len(exits) >= exits_required,
            "occupant-load tiers; multi-story business needs two (IBC-typical)")

        # 2. exit separation (straight line between the two most remote exits)
        frac = rules["exit_separation_fraction_of_diagonal"][
            "sprinklered" if sprinklered else "unsprinklered"]
        sep_req_m = diagonal_m * frac
        sep_m = 0.0
        for i in range(len(exits)):
            for j in range(i + 1, len(exits)):
                d = math.hypot(exits[i]["x_mm"] - exits[j]["x_mm"],
                               exits[i]["y_mm"] - exits[j]["y_mm"]) / MM_PER_M
                sep_m = max(sep_m, d)
        if len(exits) >= 2:
            add("exit_separation_m", round(sep_req_m, 2), round(sep_m, 2),
                sep_m >= sep_req_m,
                f"diagonal {diagonal_m:.1f} m x {frac:g} ({'sprinklered' if sprinklered else 'unsprinklered'})")
        else:
            checks.append({"check": "exit_separation_m", "status": "not_applicable",
                           "reason": "There is no pair of exits to compare. The required count is checked separately."})

        # 3. egress width: total, and per-exit minimum
        per_occ = rules["egress_width_mm_per_occupant"][
            "stairs" if stories > 1 else "doors_corridors"]
        total_req = occupant_load * per_occ
        total_prov = sum(float(e.get("width_mm", 0)) for e in exits)
        add("total_egress_width_mm", round(total_req), round(total_prov),
            total_prov >= total_req,
            f"{occupant_load} occupants x {per_occ} mm ({'stair' if stories > 1 else 'door'} factor)")
        min_w = (rules["min_widths_mm"]["exit_stair"] if occupant_load >= 50
                 else rules["min_widths_mm"]["stair_serving_under_50"]) if stories > 1 \
            else rules["min_widths_mm"]["door_clear"]
        narrow = [e.get("name", "?") for e in exits if float(e.get("width_mm", 0)) < min_w]
        add("min_exit_width_mm", min_w,
            min(float(e.get("width_mm", 0)) for e in exits),
            not narrow, "BCI 9.04 stair width" if stories > 1 else "door clear width")
        if narrow:
            warnings.append(f"Exits below minimum width: {', '.join(narrow)}.")

        # 4. travel distance
        if travel_distances_m:
            limit = rules["max_travel_distance_m"][
                "business_sprinklered" if sprinklered else "business_unsprinklered"]
            worst = max(travel_distances_m)
            basis = "business limits (IBC-typical)"
            if occupancy != "business":
                basis += '; no {0}-specific limit in the library - verify'.format(occupancy)
                warnings.append("Travel-distance limit uses business values for '{0}' occupancy; verify the governing code.".format(occupancy))
            add("max_travel_distance_m", limit, round(worst, 1), worst <= limit, basis)
        else:
            checks.append({"check": "max_travel_distance_m", "status": "unreviewed",
                           "reason": "No measured travel distances were supplied."})

        # 5. dead-end corridor
        if dead_end_m > 0:
            limit = rules["max_dead_end_corridor_m"][
                "sprinklered_business" if sprinklered else "default"]
            add("max_dead_end_m", limit, round(dead_end_m, 1), dead_end_m <= limit,
                "sprinklered" if sprinklered else "unsprinklered default")
        elif no_dead_end:
            checks.append({"check": "max_dead_end_m", "status": "not_applicable", "provided": 0,
                           "reason": "The caller confirmed that the floor has no dead-end corridor."})
        else:
            checks.append({"check": "max_dead_end_m", "status": "unreviewed",
                           "reason": "Provide the measured longest dead end or confirm that none exists."})

        if floor_elevation_mm is None:
            checks.append({"check": "exit_floor_level", "status": "unreviewed",
                           "reason": "No floor elevation was supplied. Thresholds were checked in plan only."})
        else:
            checks.append({"check": "exit_floor_level", "status": "pass", "passed": True,
                           "reason": f"All measured threshold heights match the floor within {Z_TOLERANCE_MM:g} mm."})

        review_status = _review_status(checks)
        return json.dumps({
            "status": "success",
            "review_status": review_status,
            "passed": review_status == "pass",
            "occupancy": occupancy,
            "occupant_load": occupant_load,
            "area_m2": round(area_m2, 1),
            **geometry,
            "checks": checks,
            "warnings": warnings,
            "source_note": rules.get("source_note", ""),
        })
