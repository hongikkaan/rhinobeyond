"""Published manual launchers must execute the drawing source in the caller's context."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


MCP = Path(__file__).resolve().parents[2] / "src/mcp"
LEGACY = Path("features/modeling/PlanSection")
DRAWING = Path("drawing/PlanSection")


def manual_fixture(tmp_path, filename):
    launcher = tmp_path / LEGACY / filename
    launcher.parent.mkdir(parents=True)
    shutil.copyfile(MCP / LEGACY / filename, launcher)
    source = tmp_path / DRAWING / filename
    source.parent.mkdir(parents=True)
    return launcher, source


def test_manual_python_uses_rhino_scope(tmp_path):
    launcher, source = manual_fixture(tmp_path, "PlanSection.py")
    source.write_text("observed.append((__name__, __file__, doc))", encoding="utf-8")
    doc = object()
    context = {"__name__": "__main__", "__file__": str(launcher), "doc": doc, "observed": []}

    exec(compile(launcher.read_bytes(), str(launcher), "exec"), context)

    assert context["observed"] == [("__main__", str(source), doc)]


@pytest.mark.parametrize("code", [0, 7])
def test_manual_pdf_forwards_options_and_exit(tmp_path, code):
    launcher, source = manual_fixture(tmp_path, "PlanSectionPDF.ps1")
    source.write_text(
        "param($Model, $OutputFolder, [string[]]$Clipping, $SmallDetails, $SectionWidthSource)\n"
        "Write-Output ($Model, $OutputFolder, ($Clipping -join ','), $SmallDetails, $SectionWidthSource)\n"
        f"exit {code}\n", encoding="utf-8")
    model = str(tmp_path / "section model.3dm")
    folder = str(tmp_path / "PDF output")
    # PowerShell callers can supply clipping arrays and named arguments out of order.
    result = subprocess.run([
        shutil.which("pwsh") or "powershell", "-NoProfile", "-NonInteractive", "-Command",
        "& $env:PS_TEST_LAUNCH -Clipping @('1F','2F') -SectionWidthSource OutputLayer "
        "-OutputFolder $env:PS_TEST_FOLDER -Model $env:PS_TEST_MODEL -SmallDetails Omit; exit $LASTEXITCODE",
    ], env={**os.environ, "PS_TEST_LAUNCH": str(launcher), "PS_TEST_MODEL": model,
            "PS_TEST_FOLDER": folder}, capture_output=True, text=True)

    assert result.stdout.splitlines() == [model, folder, "1F,2F", "Omit", "OutputLayer"], result.stderr
    assert result.returncode == code
