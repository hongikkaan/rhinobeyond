"""Reconstruct a native overlay from a validation record, without Rhino geometry."""
from __future__ import annotations

import math
from pathlib import Path

from . import design_codes, native_structure
from .store import validation_counts


class Unavailable(ValueError):
    """The saved run cannot supply the requested view."""


class _SavedLoads:
    def __init__(self, asset_spec):
        self.basis = asset_spec["basis"]
        self._loads = asset_spec["loads"]

    def lookup(self, asset_id, category=""):
        return self._loads[asset_id]


def _check_value(saved, regenerated, precision, name):
    """Old reports kept rounded values; accept only equality within that rounding."""
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in (saved, regenerated)):
        raise Unavailable(f"The recorded {name} is unavailable.")
    if not math.isclose(saved, regenerated, rel_tol=1e-10, abs_tol=precision):
        raise Unavailable(f"The recorded {name} ({saved:g}) differs from the regenerated value ({regenerated:g}).")


def _saved_review(run):
    result = run.get("result")
    if not result:
        raise Unavailable("The historical record does not contain solved results.")
    saved = dict(result, counts=validation_counts(run), passed=run["passed"], status=run["status"])
    if "review_status" not in saved:
        # Keep the recorded outcome. Older results have no item-level checks.
        saved["review_status"] = "partial_pass" if run["status"] == "indicative" else run["status"]
    return saved


def _regenerate(inputs, saved, view):
    metrics = saved.get("results") or {}
    model = inputs["model"]
    profile = inputs["design_profile"]
    code = design_codes.Profile(profile["id"], profile["name"], profile["basis"], profile["values"],
                               unverified=tuple(profile.get("unverified") or []), origin=profile.get("origin", "saved"))
    assets = inputs["asset_load_spec"]
    if assets is not None:
        assets = {"placements": assets["placements"], "table": _SavedLoads(assets), "catalogue": assets["catalogue"]}
    common = dict(fixed_supports=inputs["fixed_supports"], self_weight=inputs["self_weight"],
                  asset_loads=assets, floor_loads=inputs["floor_load_spec"], design_basis=inputs["design_basis"],
                  uls=inputs["uls_expression"] if code.factored else None, connections=inputs["connections"],
                  stability=inputs["stability"], design_code=code, fabrication=inputs["fabrication"])
    load, material = inputs["load_kn"], inputs["material"]
    span = metrics.get("span_m") or inputs.get("span_m")
    stations = inputs["validation_stations"]
    if stations != native_structure.VALIDATION_STATIONS:
        raise Unavailable("The saved sampling scheme is unavailable.")

    if view == "buckling":
        alpha = (metrics.get("stability") or {}).get("alpha_cr") or {}
        if not any(value is not None for value in alpha.values()):
            raise Unavailable("The saved run has no recorded critical load factor for a buckling view.")
        view_result, span = native_structure.view_result(model, load, material, span_m=span, view=view, **common)
        buckling = view_result["buckling"]
        recorded = alpha.get(buckling["combination"])
        _check_value(recorded, buckling["alpha_cr"], 0.0005, "critical load factor")
        # Keep archived display precision unless rounding would contradict the regenerated mode.
        limit = native_structure.ALPHA_CR_LIMIT
        if recorded is not None and (recorded <= limit) == (buckling["alpha_cr"] <= limit):
            view_result["recorded_buckling_alpha"] = recorded
        return view_result, span

    # Restore the report's sampling and use exactly the archived inputs. A mismatch
    # after a solver update cannot masquerade as the original run.
    analysis = native_structure.DesignAnalysis(model, load, material, **common)
    regenerated = native_structure.validate(model, inputs["structure_type"].lower(), load, material,
        span_m=inputs.get("span_m"), limit_ratio=inputs["deflection_limit_ratio"], _analysis=analysis, **common)
    actual = regenerated["results"]
    for key, precision in (("max_deflection_mm", 0.000500001), ("deflection_limit_mm", 0.000500001),
                           ("utilization_ratio", 0.00005), ("reactions_kn", 0.000500001)):
        _check_value(metrics.get(key), actual.get(key), precision, key)
    return native_structure.view_result(model, load, material, span_m=span, stations=stations,
                                        view=view, _analysis=analysis, **common)


def saved_view(run, view, model_path):
    if view not in {"deflection", "buckling"}:
        raise Unavailable("view must be 'deflection' or 'buckling'.")
    analysis = run.get("analysis") or {}
    if run.get("analysis_method") != "native" or analysis.get("engine") != "native":
        raise Unavailable("Only native validations with archived inputs can be shown.")
    archived_path = analysis.get("model_path")
    if model_path and archived_path and Path(model_path).resolve() != Path(archived_path).resolve():
        raise Unavailable("The validation belongs to a different connected model.")
    saved = _saved_review(run)
    if model_path and not archived_path:
        saved["warnings"] = [*(saved.get("warnings") or []),
                             "This historical run has no saved model identity. Only its archived coordinates are shown."]

    try:
        inputs = analysis["inputs"]
        request = {"load_kn": inputs["load_kn"], "material": inputs["material"], "self_weight": inputs["self_weight"],
                   "deflection_limit_ratio": inputs["deflection_limit_ratio"]}
        archive = analysis.get("overlay")
        if archive and view == "deflection":
            result, span = archive["result"], archive["span_m"]
            _check_value(saved["results"]["max_deflection_mm"], result["max_displacement_mm"], 0, "displacement")
        else:
            result, span = _regenerate(inputs, saved, view)
        if not result["elements"]:
            raise Unavailable("No usable member samples were preserved for display.")
    except Unavailable:
        raise
    except (ValueError, TypeError, KeyError) as exc:
        raise Unavailable("The record lacks usable display samples or reproducible analysis inputs.") from exc
    return request, result, span, saved
