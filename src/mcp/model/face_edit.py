"""Planar-face request validation and public execution receipts."""
from __future__ import annotations

import json
import math
import uuid


_BATCH_VERSION = 2
_MAX_EDITS = 32
_MAX_CRC = 0xFFFFFFFF
_REOBSERVE = "같은 배치를 재실행하지 말고 대상 객체와 면을 다시 조회하세요."


def _request(object_id, face_index, expected_geometry_crc, translation):
    try:
        identity = uuid.UUID(object_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("object_id must be a nonempty object GUID.") from exc
    if not identity.int:
        raise ValueError("object_id must be a nonempty object GUID.")
    if type(face_index) is not int or not 0 <= face_index <= 0x7FFFFFFF:
        raise ValueError("face_index must be a nonnegative int32 from a current Brep observation.")
    if type(expected_geometry_crc) is not int or not 0 <= expected_geometry_crc <= _MAX_CRC:
        raise ValueError("expected_geometry_crc must be the observed uint32 geometry_crc.")
    if (not isinstance(translation, list) or len(translation) != 3
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in translation)):
        raise ValueError("translation must contain three finite numbers in document units.")
    return dict(object_id=str(identity), face_index=face_index,
                expected_geometry_crc=expected_geometry_crc, translation=translation)


def batch_request(edits, stop_on_prepare_error, model_path):
    if not isinstance(model_path, str) or not model_path.strip():
        raise ValueError("A bound model path is required.")
    if type(stop_on_prepare_error) is not bool:
        raise ValueError("stop_on_prepare_error must be an explicit boolean.")
    if not isinstance(edits, list) or not 1 <= len(edits) <= _MAX_EDITS:
        raise ValueError(f"edits must contain 1..{_MAX_EDITS} face-edit objects.")
    normalized, identities = [], set()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"object_id", "face_index", "expected_geometry_crc", "translation"}:
            raise ValueError("Each edit needs object_id, face_index, expected_geometry_crc and translation only.")
        item = _request(**edit)
        if item["object_id"] in identities:
            raise ValueError("A batch accepts one face per distinct object; observe changed faces before another edit of the same object.")
        identities.add(item["object_id"])
        normalized.append(item)
    return dict(edits=normalized, stop_on_prepare_error=stop_on_prepare_error, expected_model_path=model_path)


def _confirmed_edit(edit, expected):
    return (isinstance(edit, dict) and edit.get("edited") is True
            and edit.get("object_id") == expected["object_id"]
            and type(edit.get("previous_geometry_crc")) is int
            and edit["previous_geometry_crc"] == expected["expected_geometry_crc"]
            and type(edit.get("geometry_crc")) is int and 0 <= edit["geometry_crc"] <= _MAX_CRC
            and edit["geometry_crc"] != expected["expected_geometry_crc"])


def _reobserve_reason(reason):
    return f"{reason} {_REOBSERVE}" if isinstance(reason, str) and reason else _REOBSERVE


def _item_error(object_id, status, reason):
    if status in {"failed", "unknown"}:
        reason = _reobserve_reason(reason)
    return dict(object_id=object_id, status=status, reason=reason)


def _receipt(executed, errors, code=None):
    if not errors:
        return dict(status="success", executed=executed, mutation_state="applied")
    unknown = any(item["status"] == "unknown" for item in errors)
    attempted = any(item["status"] == "failed" for item in errors)
    return dict(status="error", executed=executed, error_code=code,
                mutation_state="unknown" if unknown else "partial" if executed else "not_started",
                requires_reconciliation=unknown or attempted,
                error=dict(message="error.items[].reason을 참고하세요.", items=errors))


def _batch_error(edits, code, status, reason):
    if not reason and status != "unknown":
        reason = "편집을 시작하지 못했습니다."
    return _receipt([], [_item_error(edit["object_id"], status, reason) for edit in edits], code)


def _known_targets(edits):
    # Receipts may need identities from arguments that never passed validation.
    targets = {}
    for item in edits if isinstance(edits, list) else ():
        try:
            identity = uuid.UUID(item["object_id"])
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if identity.int:
            targets[str(identity)] = {"object_id": str(identity)}
    return targets.values()


def invalid_arguments(edits, reason):
    targets = _known_targets(edits)
    if not targets:
        return dict(status="error", executed=[], error_code="invalid_arguments", mutation_state="not_started",
                    requires_reconciliation=False, error=dict(message=reason, items=[]))
    return _batch_error(targets, "invalid_arguments", "not_attempted", reason)


def unconfirmed(edits, reason):
    """The caller lost the worker receipt after dispatch."""
    targets = _known_targets(edits)
    if not targets:
        return dict(status="error", executed=[], error_code="face_edit_unconfirmed",
                    mutation_state="unknown", requires_reconciliation=True,
                    error=dict(message=_reobserve_reason(reason), items=[]))
    return _batch_error(targets, "face_edit_unconfirmed", "unknown", reason)


def _decode(response, edits):
    code = response.get("error_code") or "face_edit_result_unconfirmed"
    result = response.get("result")
    mutation = response.get("mutation_state")
    if (response.get("status") not in {"success", "error"} or mutation in {"unknown", "not_started"}
            or response.get("result_error") or not isinstance(result, dict) or not isinstance(result.get("items"), list)):
        state = "not_attempted" if mutation == "not_started" else "unknown"
        return _batch_error(edits, code, state, response.get("message"))

    # Bind each receipt to the requested GUID and CRC. Order alone is not evidence.
    by_id = {}
    for item in result["items"]:
        if isinstance(item, dict) and isinstance(item.get("object_id"), str):
            object_id = item["object_id"]
            by_id[object_id] = item if object_id not in by_id else None
    executed, errors = [], []
    for edit in edits:
        object_id = edit["object_id"]
        item = by_id.get(object_id)
        if _confirmed_edit(item, edit) and item.get("status") == "applied":
            executed.append(object_id)
            continue
        state = item.get("status") if item else None
        reason = item.get("reason") if item else None
        if state not in {"rejected", "failed", "not_attempted", "unknown"} or not isinstance(reason, str) or not reason:
            state, reason = "unknown", None
        errors.append(_item_error(object_id, state, reason))
    return _receipt(executed, errors, code)


def dispatch(payload, send):
    """Gate on support for both prepare policies before attempting any mutation."""
    edits = payload["edits"]
    try:
        context = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        if not isinstance(context, dict) or context.get("status") != "success":
            raise ValueError("Could not verify the bound Bridge's face-edit capability.")
        version = context.get("capabilities", {}).get("face_edit_batch", 0)
        if type(version) is not int or version < _BATCH_VERSION:
            return _batch_error(edits, "unsupported_face_edit", "not_attempted",
                                f"Load a Bridge with face_edit_batch>={_BATCH_VERSION} before editing planar faces.")
    except Exception as exc:
        return _batch_error(edits, "face_edit_not_started", "not_attempted", str(exc))

    try:
        raw = send(json.dumps({"type": "edit_planar_faces", **payload}).encode("utf-8"), timeout=60.0)
        response = json.loads(raw)
        if not isinstance(response, dict):
            raise ValueError("The Bridge returned an invalid face-edit execution result.")
        return _decode(response, edits)
    except Exception as exc:
        return _batch_error(edits, "face_edit_unconfirmed", "unknown", str(exc))
