import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, Mock

import pytest

from almond_mcp.runtime import desktop_runtime
from bridge import RhinoBackend
from process_identity import process_identity, process_identity_alive, process_identity_from_handle, process_start_ticks
from project import connection_paths
from purge import Process, classify, planned


SRC = Path(__file__).resolve().parents[2]
RUNTIME = SRC / "runtime"


def test_separate_window_loads_shipped_engine(monkeypatch):
    # Check the shipped DLL lookup without loading Rhino or a CLR assembly.
    system = MagicMock()
    reflection = Mock()
    for name, module in {
        "System": system,
        "System.Diagnostics": system.Diagnostics,
        "System.Net.NetworkInformation": system.Net.NetworkInformation,
        "System.Reflection": reflection,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    backend = RhinoBackend("ready.json", "token", "model.3dm", 42)
    bridge = backend.create(5501)

    selected, = reflection.Assembly.LoadFrom.call_args.args
    shipped = SRC / "rhp" / "RhinoAlmondBridge" / "plugin-runtime" / "Almond.Engine.dll"
    assert Path(selected).samefile(shipped)
    assert bridge is system.Activator.CreateInstance.return_value


@pytest.mark.parametrize("entry", [
    SRC / "beyond" / "codex_host.py",
    RUNTIME / "beyond" / "codex_host.py",
    RUNTIME / "mcp_server.py",
    "almond_mcp.asset.asset_repository",
    "almond_mcp.features.assets.asset_repository",
])
def test_desktop_bootstrap_accepts_documented_entries(entry):
    assert Path(desktop_runtime.__file__).resolve() == RUNTIME / "desktop_runtime.py"
    args = ["-m", entry] if isinstance(entry, str) else [str(entry)]
    desktop_runtime._validate_args(["-X", "utf8", "-B", *args])


@pytest.mark.parametrize("entry", [
    SRC / "mcp" / "runtime" / "mcp_server.py",
    SRC / "codex_host.py",
    "almond_mcp.unrelated",
])
def test_desktop_bootstrap_rejects_other_entries(entry):
    args = ["-m", entry] if isinstance(entry, str) else [str(entry)]
    with pytest.raises(ValueError, match="Only Almond runtime entry points"):
        desktop_runtime._validate_args(args)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process handles")
def test_retained_handle_proves_exit():
    with subprocess.Popen([sys.executable, "-B", "-c", "pass"]) as child:
        child.wait(timeout=10)
        identity = process_identity_from_handle(child.pid, int(child._handle))

    assert process_identity_alive(identity) is False

    live = process_identity(os.getpid())
    assert process_identity_alive(live) is True
    assert process_identity_alive({**live, "process_start_ticks": "1"}) is False
    assert process_start_ticks(live["pid"]) == live["process_start_ticks"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process errors")
@pytest.mark.parametrize(("error", "expected"), [(5, None), (87, False)])
def test_inaccessible_identity_stays_unknown(monkeypatch, error, expected):
    import ctypes

    kernel = Mock()
    kernel.OpenProcess.return_value = None
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel))
    monkeypatch.setattr(ctypes, "get_last_error", lambda: error)
    assert process_identity_alive({"pid": 1, "process_start_ticks": "1"}) is expected


def test_cleanup_matches_both_exact_checkout_paths():
    roots = (RUNTIME, SRC / "mcp" / "runtime", SRC / "unrelated")
    entries = [Process(index, 0, index, "python.exe", sys.executable,
                       [sys.executable, "-X", "utf8", str(root / "mcp_server.py"), "--port", "5501"])
               for index, root in enumerate(roots, 1)]

    assert [(target.process.pid, target.slot) for target in classify(entries)] == [(1, "A"), (2, "A")]


def test_cleanup_identifies_document_codex_by_its_server():
    python = SRC / "engine" / ".venv" / "Scripts" / "python.exe"
    server = RUNTIME / "mcp_server.py"
    foreign = SRC / "unrelated"
    cases = [
        (python, server, "rhino_session"),
        (python, SRC / "mcp" / "runtime" / "mcp_server.py", "almond_parallel_cli"),
        (foreign / "python.exe", server, "rhino_session"),
        (python, foreign / "mcp_server.py", "rhino_session"),
        (python, server, "other_server"),
    ]
    processes = []
    for pid, (interpreter, script, name) in enumerate(cases, 1):
        args = ["codex.exe", "-c", f"mcp_servers.{name}.command='{interpreter}'",
                "-c", f"mcp_servers.{name}.args=['-B','-X','utf8','-u','{script}','--port','5502','--session','{server}']",
                "-c", f"mcp_servers.{name}.enabled=true"]
        processes.append(Process(pid, 0, pid, "codex.exe", "codex.exe", args))

    # A running document's MCP child must stay out of the default cleanup list.
    processes.append(Process(6, 1, 6, "python.exe", str(python),
                             [str(python), "-B", str(server), "--port", "5502"]))
    for pid, override in ((7, "mcp_servers.rhino_session.enabled=false"),
                          (8, f"mcp_servers.rhino_session.args=['-cpass','{server}']")):
        processes.append(Process(pid, 0, pid, "codex.exe", "codex.exe", [*processes[0].argv, "-c", override]))
    targets = classify(processes)
    assert [(t.process.pid, t.kind, t.slot) for t in targets] == [
        (1, "codex", "B"), (2, "codex", "B"), (6, "mcp", "B"),
    ]
    assert planned(targets, "leftovers") == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell launcher")
def test_separate_window_sets_model_temp_for_child(tmp_path):
    inherited = tmp_path / "inherited"
    inherited.mkdir()
    model = tmp_path / "fixture.3dm"
    model.touch()
    # Use the same project preparation that the separate-window launcher invokes.
    project_temp = Path(connection_paths(model, "A", "a" * 32, create=True)["temp"])
    assert project_temp.is_dir()
    probe = tmp_path / "launch-probe.ps1"
    probe.write_text(
        r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
# Exercise the real child setup without running slot allocation or Rhino.
$tokens = $null
$errors = $null
$source = [Management.Automation.Language.Parser]::ParseFile(
    $env:ALMOND_TEST_LAUNCH, [ref]$tokens, [ref]$errors)
if ($errors) { throw ($errors -join [Environment]::NewLine) }
$setup = $source.FindAll({
    param($node)
    $node -is [Management.Automation.Language.AssignmentStatementAst] -and
    $node.Extent.Text -match '^\$psi(?:=|\.(?!Arguments))'
}, $true) | ForEach-Object { $_.Extent.Text }
$config = @{rhino_exe = Join-Path $PSHOME 'powershell.exe'}
$project = @{project_dir = $env:ALMOND_TEST_PROJECT; model_path = 'fixture.3dm'; temp = $env:ALMOND_TEST_TEMP}
$folder = $env:ALMOND_TEST_PROJECT
$launch = @{token = 'fixture-token'}
. ([ScriptBlock]::Create($setup -join [Environment]::NewLine))

# Keep the selected environment and run a disposable .NET temp-path probe.
$psi.Arguments = '-NoProfile -NonInteractive -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Console]::Write([IO.Path]::GetTempFileName())"'
$psi.RedirectStandardOutput = $true
$psi.StandardOutputEncoding = [Text.Encoding]::UTF8
$psi.CreateNoWindow = $true
$child = [Diagnostics.Process]::Start($psi)
try {
    if (-not $child.WaitForExit(5000) -or $child.ExitCode) { throw 'Child temp-path probe failed' }
    $child.StandardOutput.ReadToEnd()
    $env:TEMP
} finally { $child.Dispose() }
""",
        encoding="ascii",
    )
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(probe)],
        env={
            **os.environ, "TEMP": str(inherited), "TMP": str(inherited),
            "ALMOND_TEST_LAUNCH": str(RUNTIME / "launch.ps1"),
            "ALMOND_TEST_PROJECT": str(tmp_path), "ALMOND_TEST_TEMP": str(project_temp),
        },
        capture_output=True, encoding="utf-8", timeout=15,
    )
    assert completed.returncode == 0, completed.stderr
    child_file, parent_temp = completed.stdout.splitlines()
    assert Path(child_file).is_file() and Path(child_file).parent == project_temp
    assert Path(parent_temp) == inherited
