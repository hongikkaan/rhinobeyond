"""Code names and verification status first, numeric parameters on request."""
from rhinobeyond.query_output import select_fields, requires_full_evidence

GROUPS = {
    "parameters": {"uls_expression", "uls_default", "deflection_limit_ratio", "imposed_floor_kn_m2", "values"},
    "source": {"origin", "sources", "source"},
    "audit": {"created_at", "updated_at"},
}

_METHOD_LABELS = {
    "native": "RhinoBeyond native",
    "api": "Karamba API",
    "template": "Audited template",
    "rule_based": "Rule-based estimate (not FEA)",
}

_VERDICT_LABELS = {
    "pass": "Pass",
    "fail": "Fail",
    "partial_pass": "Partial pass",
    "indicative": "Indicative only",
    "incomplete": "Incomplete",
}

def project(payload: dict, groups: list[str] | None) -> dict:
    if requires_full_evidence(payload):
        return payload
    result = dict(payload)
    result["profiles"] = [select_fields(item, groups, {"id", "name", "basis", "verified", "unverified"}, GROUPS)
                          for item in payload.get("profiles", [])]
    return result


def validation_result(payload):
    if not isinstance(payload, dict):
        return payload
    result = dict(payload)
    status = result.get("status")
    if status == "indicative":
        result["passed"] = None
    if status in {"error", "fail", "indicative"} and result.get("verdict"):
        result.setdefault("message", result["verdict"])

    # The bridge serializes unavailable metrics with numeric defaults.
    metrics = result.get("results")
    if isinstance(metrics, dict):
        metrics = dict(metrics)
        if metrics.get("displacement_available") is False:
            metrics.pop("max_deflection_mm", None)
        if metrics.get("utilization_available") is False:
            metrics.pop("utilization_ratio", None)
            metrics.pop("per_element_utilization", None)
        result["results"] = metrics
    return result


def validation_display(payload, engine):
    """Put the actual method and its verdict first in the live response only."""
    result = validation_result(payload)
    if not isinstance(result, dict):
        return result

    status = result.get("status")
    metrics = result.get("results")
    method = metrics.get("analysis_method") if isinstance(metrics, dict) else None
    actual = _METHOD_LABELS.get(method, "Not confirmed") if isinstance(method, str) else "Not confirmed"
    review = result.get("review_status") or status
    verdict = _VERDICT_LABELS.get(review, "Not assessed") if isinstance(review, str) else "Not assessed"
    verdict_label = "Estimate verdict" if method == "rule_based" else "Verdict"

    if status in ("error", "unavailable"):
        # Both backends can initialize a method before producing a calculation result.
        if isinstance(metrics, dict):
            metrics.pop("analysis_method", None)
        actual, verdict, verdict_label = "No calculation result", "Not assessed", "Verdict"

    message = f"Requested: {engine.capitalize()} / Actual: {actual} / {verdict_label}: {verdict}."
    detail = result.pop("message", None) or result.get("verdict")
    if detail:
        message += f"\n{detail}"
    return {"message": message, **result}
