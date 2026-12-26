"""Decide whether a strict structural export admits native analysis or fallback."""
import re

_SHELL_REJECTION = "unsupported_shell"  # StructureModelExport's internal reason.
_DASHED_GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_GUID = re.compile(rf"(?:{_DASHED_GUID}|[0-9a-f]{{32}}|\{{{_DASHED_GUID}\}}|\({_DASHED_GUID}\))", re.I)
_HEX_GUID = re.compile(r"\{0x[0-9a-f]{1,8},0x[0-9a-f]{1,4},0x[0-9a-f]{1,4},"
                       r"\{0x[0-9a-f]{1,2}(?:,0x[0-9a-f]{1,2}){7}\}\}", re.I)


def _is_object_guid(value):
    # ModelConditioner uses Guid.TryParse and rejects Guid.Empty in strict mode.
    text = value.strip()
    return (any(c in "123456789abcdefABCDEF" for c in text)
            and bool(_GUID.fullmatch(text) or _HEX_GUID.fullmatch("".join(text.split()))))


def _is_shell_rejection(issues, guids):
    # The bridge echoes the original request spelling for each rejected object.
    requested = set(guids)
    if not all(_is_object_guid(guid) for guid in requested):
        return False

    rejected = set()
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("reason") != _SHELL_REJECTION:
            return False
        guid, message = issue.get("guid"), issue.get("message")
        if not isinstance(guid, str) or guid not in requested or guid in rejected:
            return False
        if not isinstance(message, str) or not message.strip():
            return False
        rejected.add(guid)
    return True


def classify_export(model, guids, engine):
    """Return a model or rejection and an optional fallback note. Reject malformed exports."""
    if not isinstance(model, dict):
        raise ValueError("The bridge returned an invalid structural model.")
    if model.get("status") == "error" and model.get("error_code") == "invalid_structure_inputs":
        message, issues = model.get("message"), model.get("invalid_objects")
        if not isinstance(message, str) or not message.strip() or not isinstance(issues, list) or not issues:
            raise ValueError("The bridge returned an invalid structural input rejection.")
        # Only a strict input rejection that confirms shell support permits a new analysis.
        if model.get("can_fallback_to_karamba", False) is True:
            if not _is_shell_rejection(issues, guids):
                raise ValueError("The bridge returned an invalid shell-only rejection.")
            if engine == "auto":
                return None, message + " Fell back to the Karamba route."
        # Preserve the public reason, including for mixed shell/non-shell rejections.
        rejected = dict(model, execution_status="failed")
        rejected.pop("can_fallback_to_karamba", None)
        rejected["invalid_objects"] = [
            dict(issue, reason="unsupported")
            if isinstance(issue, dict) and issue.get("reason") == _SHELL_REJECTION else issue
            for issue in issues
        ]
        return rejected, None
    if model.get("status") != "ok" or model.get("strict_native") is not True:
        message = model.get("message") if model.get("status") == "error" else None
        if not isinstance(message, str) or not message:
            message = "The bridge cannot verify all requested structural inputs (update rhinobeyondbridge)."
        raise ValueError(message)
    if model.get("shells"):
        raise ValueError("The bridge export contains shells without a confirmed shell-only rejection.")
    members = model.get("members")
    if not isinstance(members, list) or any(not isinstance(item, dict) for item in members):
        raise ValueError("The bridge returned invalid structural members.")
    if not members:
        raise ValueError("No line members found for the given GUIDs.")
    return model, None
