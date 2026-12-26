"""Drive both panel receivers with the native solver's report payload offline."""
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

import pytest

from rhinobeyond.analysis import structure_study

ROOT = Path(__file__).resolve().parents[2]


def solve_panel(view, load_kn):
    base, top = [0, 0, 0], [0, 0, 3]
    model = {"status": "ok", "anchor_points": [base], "members": [{
        "source_guids": ["00000000-0000-0000-0000-000000000001"],
        "points": [base, top], "section": {"shape": "solid_rectangle", "width": 0.05, "height": 0.05},
    }]}
    request = dict(protocol=1, model=model, settings=dict(view=view, load_kn=load_kn, material="Steel",
                                                         self_weight=False, stability="off"))
    reply = StringIO()
    assert structure_study.main(StringIO(json.dumps(request)), reply) == 0
    return json.loads(reply.getvalue())


def panel_report(reply) -> dict[str, Any]:
    # Same projection as AnalysisWorkspace.FinishNative; Rhino drawing is not run here.
    snapshot = {"segments": [{"a": [0, 0, 0], "b": [0, 0, 3]}], "objects": 1, "beams": 1, "shells": 0}
    return dict(kind="result", model=snapshot, settings=reply["settings"], created_at="2026-01-01T00:00:00Z",
                result=reply["validation"], native=dict(solver=reply.get("solver"), version=reply["version"],
                view=reply["settings"]["view"], drawn=True, buckling=reply.get("buckling")))


@pytest.mark.parametrize("web", ["src/bridge/Asset_Panel/web", "src/rhp/RhinoBeyondBridge/plugin-runtime/archive/ui"],
                         ids=["source", "bundle"])
def test_buckling_view_verdict(tmp_path, web):
    web = ROOT / web
    for filename in ("analysis-view.mjs", "preferences.mjs", "karamba.js", "results-view.mjs", "results.js"):
        shutil.copyfile(web / filename, tmp_path / filename)
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")

    buckling = solve_panel("buckling", 25)
    deflection = solve_panel("deflection", 25)
    assert buckling["draw"]["review_status"] == "fail"
    assert 0.79 < buckling["buckling"]["alpha_cr"] < 0.81
    assert buckling["validation"]["review_status"] == "partial_pass"
    for reply in (buckling, deflection):
        reply["validation"]["results"].pop("solve_ms")
    assert buckling["validation"] == deflection["validation"]

    # Both sides round to 1.00 on screen; only the raw factor decides.
    alpha_load = 25 * buckling["buckling"]["alpha_cr"]
    near_fail = solve_panel("buckling", alpha_load / 0.9999)
    near_stable = solve_panel("buckling", alpha_load / 1.0001)
    assert near_fail["buckling"]["alpha_cr"] < 1 < near_stable["buckling"]["alpha_cr"]
    exact = deepcopy(panel_report(near_fail))
    exact["native"]["buckling"]["alpha_cr"] = 1
    legacy = panel_report(deflection)
    legacy["native"].pop("buckling")
    karamba = deepcopy(panel_report(deflection))
    karamba.pop("native")
    karamba["settings"]["engine"] = "karamba"
    karamba["result"]["results"]["analysis_method"] = "api"
    karamba["result"].update(status="pass", review_status="pass")
    reports = [panel_report(buckling), panel_report(near_fail), exact,
               panel_report(near_stable), legacy, karamba]
    command = ["node", str(ROOT / "tests/integration/analysis_panel_fixture.mjs"), str(tmp_path)]
    run = subprocess.run(command, input=json.dumps(reports), capture_output=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["reports"] == reports  # Rendering cannot change the saved validation.
    failure, near, boundary, stable, deflected, api = result["rendered"]
    for screen in (failure, near, boundary):
        assert screen["analysis-outcome"]["text"] == "Validation: Partial pass"
        assert screen["verdict"]["text"] == "Partial pass"
        assert screen["analysis-status"]["state"] == "error"
        assert screen["analysis-message"]["text"].startswith("Buckling view: Fail")
        assert "the buckling mode is drawn" in screen["diagram-caption"]["text"]
        assert screen["stability-block"]["state"] == screen["sum-alpha"]["state"] == "fail"
        assert screen["stability-value"]["text"] == "Buckling view: Fail"
        assert screen["sum-alpha"]["text"] == "Buckling view: Fail"
        for item in ("stability-basis", "sum-alpha-note"):
            assert "≤ 1" in screen[item]["text"]
            assert buckling["buckling"]["combination"] in screen[item]["text"]
    assert stable["stability-value"]["text"] == "αcr = 1.00"
    assert stable["sum-alpha"]["text"] == "1.00"
    assert stable["stability-block"]["state"] == stable["sum-alpha"]["state"] == ""
    assert stable["analysis-status"]["state"] != "error"
    assert deflected["stability-block"]["hidden"] is True
    assert "the deformed shape is drawn" in deflected["diagram-caption"]["text"]
    assert deflected["verdict"]["text"] == "Partial pass"
    assert api["verdict"]["text"] == "Pass" and api["sum-alpha"]["text"] == "—"
