"""Check the measured exit thresholds and any associated document identities."""

import json
from math import hypot

from rhinobeyond.tool_response import DocumentConnectionRequired
from rhinobeyond.inspect.object_queries import dispatch, object_ids

from .footprint import XY_TOLERANCE_MM, Z_TOLERANCE_MM, contains


OBSERVATION_LIMIT = 200
UNAVAILABLE_PREFIX = "IDs are not top-level model objects: "


def invalid_exits(exits, footprint, elevation, send):
    ids = {}
    for index, exit_ in enumerate(exits):
        if "object_id" in exit_:
            try:
                ids[index] = object_ids([exit_["object_id"]], 1, required=True)[0]
            except (AttributeError, ValueError):
                ids[index] = None

    unavailable = _unavailable_objects(send, list(dict.fromkeys(guid for guid in ids.values() if guid)))
    seen_guids, seen_xy, invalid = set(), [], []
    for index, exit_ in enumerate(exits):
        guid = ids.get(index)
        x, y, z = (exit_.get(axis) for axis in ("x_mm", "y_mm", "z_mm"))
        if index in ids and guid is None:
            code, reason = "invalid_object_id", "The exit object ID must be a nonempty Rhino GUID."
        elif guid in unavailable:
            code, reason = "object_unavailable", unavailable[guid]
        elif x is None or y is None or (elevation is not None and z is None):
            code = "threshold_unconfirmed"
            coordinates = "XYZ" if elevation is not None else "XY"
            reason = f"Provide the measured World {coordinates} coordinates of the threshold center in mm."
        elif not contains(footprint, x, y):
            code, reason = "outside_footprint", "The threshold center is outside the floor footprint in World XY."
        elif elevation is not None and abs(z - elevation) > Z_TOLERANCE_MM:
            code = "different_floor"
            reason = (f"Threshold Z {z:g} mm differs from floor elevation {elevation:g} mm "
                      f"by more than {Z_TOLERANCE_MM:g} mm.")
        elif guid in seen_guids or any(hypot(x - px, y - py) <= XY_TOLERANCE_MM for px, py in seen_xy):
            code, reason = "duplicate_exit", "An exit object or threshold center was already supplied."
        else:
            if guid:
                seen_guids.add(guid)
            seen_xy.append((x, y))
            continue

        details = {key: exit_[key] for key in ("object_id", "name", "x_mm", "y_mm", "z_mm") if key in exit_}
        invalid.append({"index": index, **details, "reason_code": code, "reason": reason})
    return invalid


def _unavailable_objects(send, ids):
    if ids and send is None:
        raise DocumentConnectionRequired
    unavailable = {}
    for start in range(0, len(ids), OBSERVATION_LIMIT):
        batch = ids[start:start + OBSERVATION_LIMIT]
        payload = dict(type="get_rhino_objects", scope="document", object_ids=batch, fields=["id"], limit=len(batch))
        raw = dispatch(send, payload, "", required_version=4)
        try:
            response = json.loads(raw)
        except (TypeError, ValueError):
            response = None
        response = response if isinstance(response, dict) else {}
        rows = response.get("objects")
        if response.get("status") == "success" and isinstance(rows, list):
            observed = {row["id"].lower() for row in rows
                        if isinstance(row, dict) and isinstance(row.get("id"), str)}
            unavailable.update(dict.fromkeys(set(batch) - observed,
                                             "The bound Rhino document did not confirm this top-level model object."))
            continue

        message = response.get("message")
        if not isinstance(message, str):
            message = "Invalid object observation response."
        # The fixed observation rejects a batch if any explicit GUID is missing.
        # Its specific missing-ID error identifies exactly which GUIDs were unavailable.
        if response.get("error_code") == "invalid_arguments" and message.startswith(UNAVAILABLE_PREFIX):
            missing = set(message.removeprefix(UNAVAILABLE_PREFIX).lower().split(","))
            if missing <= set(batch):
                unavailable.update(dict.fromkeys(missing,
                                                 "The GUID is not a top-level model object in the bound Rhino document."))
                continue
        unavailable.update(dict.fromkeys(batch, f"Could not verify the GUID in the bound Rhino document: {message}"))
    return unavailable
