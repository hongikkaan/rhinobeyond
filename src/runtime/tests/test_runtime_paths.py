import base64
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from unittest.mock import MagicMock, Mock

import pytest

from rhinobeyond.runtime import desktop_runtime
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
    shipped = SRC / "rhp" / "RhinoBeyondBridge" / "plugin-runtime" / "RhinoBeyond.Engine.dll"
    assert Path(selected).samefile(shipped)
    assert bridge is system.Activator.CreateInstance.return_value


@pytest.mark.parametrize("entry", [
    SRC / "beyond" / "codex_host.py",
    RUNTIME / "beyond" / "codex_host.py",
    RUNTIME / "beyond" / "dot_host.py",
    RUNTIME / "beyond" / "antigravity_host.py",
    RUNTIME / "beyond" / "tools" / "launch_integration_rhino.py",
    RUNTIME / "mcp_server.py",
    "rhinobeyond.asset.asset_repository",
    "rhinobeyond.features.assets.asset_repository",
])
def test_desktop_bootstrap_accepts_documented_entries(entry):
    assert Path(desktop_runtime.__file__).resolve() == RUNTIME / "desktop_runtime.py"
    args = ["-m", entry] if isinstance(entry, str) else [str(entry)]
    desktop_runtime._validate_args(["-X", "utf8", "-B", *args])


@pytest.mark.parametrize("entry", [
    SRC / "mcp" / "runtime" / "mcp_server.py",
    SRC / "codex_host.py",
    "rhinobeyond.unrelated",
])
def test_desktop_bootstrap_rejects_other_entries(entry):
    args = ["-m", entry] if isinstance(entry, str) else [str(entry)]
    with pytest.raises(ValueError, match="Only RhinoBeyond runtime entry points"):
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


def _worker_args(server, port, token="a" * 32, project="C:/fixture"):
    ready = f"{project}/.rhinobeyond/.sessions/{token}/ready.json"
    return [str(server), "--port", port, "--session", ready, "--token", token]


def test_cleanup_matches_both_exact_checkout_paths():
    roots = (RUNTIME, SRC / "mcp" / "runtime", SRC / "unrelated")
    entries = [Process(index, 0, index, "python.exe", sys.executable,
                       [sys.executable, "-X", "utf8", *_worker_args(root / "mcp_server.py", "5501")])
               for index, root in enumerate(roots, 1)]

    assert [(target.process.pid, target.slot) for target in classify(entries)] == [(1, "A"), (2, "A")]


def test_cleanup_requires_current_button_and_generation():
    def button(pid, name):
        return Process(pid, 0, pid, "cmd.exe", "cmd.exe", ["cmd.exe", "/c", str(RUNTIME / name)])

    old = _worker_args(RUNTIME / "mcp_server.py", "5501")
    old[4] = old[4].replace(".rhinobeyond", ".almond")
    processes = [button(1, "Almond 시작.cmd"), button(2, "RhinoBeyond 시작.cmd"),
                 Process(3, 0, 3, "python.exe", sys.executable, [sys.executable, *old])]
    assert [entry.process.pid for entry in classify(processes)] == [2]


def test_cleanup_identifies_document_codex_by_its_server():
    python = SRC / "engine" / ".venv" / "Scripts" / "python.exe"
    server = RUNTIME / "mcp_server.py"
    foreign = SRC / "unrelated"
    cases = [
        (python, server, "rhinobeyond"),
        (python, SRC / "mcp" / "runtime" / "mcp_server.py", "almond_parallel_cli"),
        (foreign / "python.exe", server, "rhinobeyond"),
        (python, foreign / "mcp_server.py", "rhinobeyond"),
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
                             [str(python), "-B", *_worker_args(server, "5502")]))
    for pid, override in ((7, "mcp_servers.rhinobeyond.enabled=false"),
                          (8, f"mcp_servers.rhinobeyond.args=['-cpass','{server}']")):
        processes.append(Process(pid, 0, pid, "codex.exe", "codex.exe", [*processes[0].argv, "-c", override]))
    targets = classify(processes)
    assert [(t.process.pid, t.kind, t.slot) for t in targets] == [
        (1, "codex", "B"), (6, "mcp", "B"),
    ]
    assert planned(targets, "leftovers") == []


def test_cleanup_identifies_antigravity_sessions_and_skips_unrelated(tmp_path):
    python = SRC / "engine" / ".venv" / "Scripts" / "python.exe"
    server = RUNTIME / "mcp_server.py"
    launcher = RUNTIME / "antigravity.ps1"
    token_a = "a" * 32
    token_b = "b" * 32
    add_dir_a = str(tmp_path / ".rhinobeyond" / "tmp" / "antigravity" / token_a)
    add_dir_b = str(tmp_path / ".rhinobeyond" / "tmp" / "antigravity" / token_b)
    processes = [
        # Launcher-owned agy.exe + mcp_server.py on slot A.
        Process(10, 1, 10, "powershell.exe", "powershell.exe",
                ["powershell.exe", "-File", str(launcher), "-Port", "5501"]),
        Process(11, 10, 11, "agy.exe", "agy.exe",
                ["agy.exe", "--add-dir", add_dir_a]),
        Process(12, 11, 12, "python.exe", str(python),
                [str(python), "-B", "-X", "utf8", "-u", *_worker_args(server, "5501", token_a, tmp_path)]),
        # Direct terminal_rhinobeyond invocation where powershell.exe is not antigravity.ps1:
        # agy.exe is matched via its .rhinobeyond/tmp/antigravity/<token> --add-dir and live mcp child/token.
        Process(20, 1, 20, "powershell.exe", "powershell.exe", ["powershell.exe", "-NoExit"]),
        Process(21, 20, 21, "agy.exe", "agy.exe",
                ["agy.exe", "--add-dir", add_dir_b]),
        Process(22, 21, 22, "python.exe", str(python),
                [str(python), "-B", "-X", "utf8", "-u", *_worker_args(server, "5502", token_b, tmp_path)]),
        # Unrelated user agy.exe session must never be classified.
        Process(30, 1, 30, "agy.exe", "agy.exe",
                ["agy.exe", "--add-dir", str(tmp_path / "other")]),
    ]

    targets = classify(processes)
    assert [(t.process.pid, t.kind, t.slot, t.orphan) for t in targets] == [
        (11, "antigravity", "A", False),
        (10, "launcher", "A", False),
        (12, "mcp", "A", False),
        (21, "antigravity", "B", False),
        (22, "mcp", "B", False),
    ]
    assert planned(targets, "leftovers") == []


def test_auto_agy_only_protects_its_slot(tmp_path):
    python = SRC / "engine" / ".venv" / "Scripts" / "python.exe"
    server = RUNTIME / "mcp_server.py"
    launcher = RUNTIME / "launch.ps1"
    token = "a" * 32
    add_dir = str(tmp_path / ".rhinobeyond" / "tmp" / "antigravity" / token)
    processes = [
        Process(10, 1, 10, "powershell.exe", "powershell.exe",
                ["powershell.exe", "-File", str(launcher), "-Target", "Auto", "-Client", "agy"]),
        Process(11, 10, 11, "agy.exe", "agy.exe", ["agy.exe", "--add-dir", add_dir]),
        Process(12, 11, 12, "python.exe", str(python),
                [str(python), "-B", *_worker_args(server, "5501", token, tmp_path)]),
        Process(13, 1, 13, "python.exe", str(python),
                [str(python), "-B", *_worker_args(server, "5502")]),
    ]

    targets = classify(processes)
    assert [(t.process.pid, t.slot) for t in targets if t.kind == "antigravity"] == [(11, "A")]
    assert [(t.process.pid, t.slot) for t in planned(targets, "leftovers")] == [(13, "B")]


@pytest.mark.parametrize("case", ["token", "missing_workspace", "slot", "unrelated", "repeated_port", "repeated_token"])
def test_cleanup_rejects_mismatch(tmp_path, case):
    python = SRC / "engine" / ".venv" / "Scripts" / "python.exe"
    server = RUNTIME / "mcp_server.py"
    token_a = "a" * 32
    token_b = "b" * 32
    add_dir = tmp_path / ".rhinobeyond" / "tmp" / "antigravity" / token_a
    agy_args = ["agy.exe"] if case == "missing_workspace" else ["agy.exe", "--add-dir", str(add_dir)]
    launcher = RUNTIME / ("antigravity.ps1" if case == "slot" else "codex.ps1")
    port = "5501" if case.startswith("repeated_") else "5502"
    repeated = {"repeated_port": ["--port=5502"], "repeated_token": ["--tok", token_b]}.get(case, [])
    processes = [
        Process(10, 1, 10, "powershell.exe", "powershell.exe",
                ["powershell.exe", "-File", str(launcher), "-Port", "5501"]),
        Process(11, 10, 11, "agy.exe", "agy.exe", agy_args),
        Process(12, 1 if case == "unrelated" else 11, 12, "python.exe", str(python),
                [str(python), "-B", *_worker_args(server, port, token_b if case == "token" else token_a, tmp_path), *repeated]),
    ]

    targets = classify(processes)
    allowed = {10, 12} if case == "unrelated" else {10}
    assert {t.process.pid for t in targets} == allowed
    assert {t.process.pid for t in planned(targets, "leftovers")} == allowed - {10}
    for mode in ("all", "force"):
        assert {t.process.pid for t in planned(targets, mode)} == allowed


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("parented", [False, True])
def test_cleanup_plan_requires_direct_worker_binding(legacy, parented):
    root = SRC / "mcp" / "runtime" if legacy else RUNTIME
    commands = [
        _worker_args(root / "mcp_server.py", "5502"),
        [str(root / "mcp_server.py"), "--port", "5502"],
        _worker_args(root / "mcp_server.py", "5511"),
        [*_worker_args(root / "mcp_server.py", "5502"), "--port", "5502"],
        _worker_args(root / "mcp_server.py", "5502"),
    ]
    parent = 1 if parented else 0
    processes = [Process(i, parent, i, "python.exe", sys.executable, [sys.executable, "-B", *cmd])
                 for i, cmd in enumerate(commands, 2)]
    if parented:
        processes.append(Process(1, 0, 1, "powershell.exe", "powershell.exe",
                                 ["powershell.exe", "-File", str(root / "codex.ps1"), "-Port", "5502"]))
        processes.extend((
            Process(7, 1, 7, "python.exe", sys.executable, [sys.executable, "mcp_server.py"]),
            Process(8, 1, 8, "python.exe", sys.executable),
            Process(9, 1, 9, "python.exe", sys.executable, [sys.executable, "status_helper.py"]),
        ))
    records = [{"pid": 6, "process_start_ticks": "6", "label": "A"}]
    targets = classify(processes, records=records)
    expected = {1, 2, 9} if parented else {2}
    for mode in ("all", "force"):
        assert {t.process.pid for t in planned(targets, mode)} == expected
    assert {t.process.pid for t in planned(targets, "leftovers")} == (set() if parented else {2})


def test_auto_launcher_record_limits_worker_plan():
    launcher = str(RUNTIME / "launch.ps1")
    server = RUNTIME / "mcp_server.py"
    processes = [
        Process(1, 0, 1, "powershell.exe", "powershell.exe",
                ["powershell.exe", "-File", launcher, "-Target", "Auto"]),
        Process(2, 1, 2, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5501")]),
        Process(3, 1, 3, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5502")]),
        Process(4, 0, 4, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5503")]),
    ]
    records = [{"pid": 1, "process_start_ticks": "1", "label": "A"}]
    targets = classify(processes, records=records)
    assert {t.process.pid for t in planned(targets, "leftovers")} == {4}
    for mode in ("all", "force"):
        assert {t.process.pid for t in planned(targets, mode)} == {1, 2, 4}


@pytest.mark.parametrize("protected", [False, True])
def test_conflicting_controller_keeps_claimed_slots(protected):
    launcher = str(RUNTIME / "launch.ps1")
    server = RUNTIME / "mcp_server.py"
    processes = [
        Process(1, 0, 1, "powershell.exe", "powershell.exe",
                ["powershell.exe", "-File", launcher, "-Target", "A"]),
        Process(2, 1, 2, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5502")]),
        Process(3, 0, 3, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5501")]),
        Process(4, 0, 4, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5502")]),
        Process(5, 0, 5, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5503")]),
    ]
    records = [{"pid": 1, "process_start_ticks": "1", "label": "B"}]
    targets = classify(processes, records=records, protected=(1,) if protected else ())
    assert {t.process.pid for t in planned(targets, "leftovers")} == {5}
    assert {(t.process.pid, t.slot) for t in targets if t.kind == "launcher"} == (set() if protected else {(1, "A")})
    for mode in ("all", "force"):
        assert {t.process.pid for t in planned(targets, mode)} == ({3, 4, 5} if protected else {1, 3, 4, 5})


@pytest.mark.parametrize("exe,protected", [("agy.exe", (2,)), ("alternate-name.exe", ()), ("node.exe", ())])
def test_live_agy_claim_survives_exclusion(tmp_path, exe, protected):
    server = RUNTIME / "mcp_server.py"
    token = "a" * 32
    workspace = tmp_path / ".rhinobeyond" / "tmp" / "antigravity" / token
    processes = [
        Process(1, 5 if exe == "node.exe" else 0, 1, exe, exe, [exe, "--add-dir", str(workspace)]),
        Process(2, 6, 3, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5501", token, tmp_path)]),
        Process(3, 0, 3, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5501", "b" * 32)]),
        Process(4, 0, 4, "python.exe", sys.executable, [sys.executable, *_worker_args(server, "5502", "c" * 32)]),
        Process(6, 1, 2, "fixture-wrapper.exe", ""),  # Snapshot keeps lineage only.
    ]
    if exe == "node.exe":
        launcher = str(RUNTIME / "launch.ps1")
        processes.append(Process(5, 0, 1, "powershell.exe", "powershell.exe", ["powershell.exe", "-File", launcher, "-Target", "A"]))
    targets = classify(processes, protected=protected)
    assert {t.process.pid for t in planned(targets, "leftovers")} == {4}
    assert 1 not in {t.process.pid for t in planned(targets, "force")}


def test_integration_rhino_launcher_relays_through_desktop_when_in_job(monkeypatch, tmp_path):
    tools_dir = RUNTIME / "beyond" / "tools"
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    import desktop_runtime as direct_desktop_runtime
    import launch_integration_rhino

    rhino = tmp_path / "Rhino.exe"
    rhino.touch()
    model = tmp_path / "Test.3dm"
    model.touch()
    monkeypatch.setattr(launch_integration_rhino, "_installed_rhino", lambda: rhino, raising=False)
    calls = []
    monkeypatch.setattr(sys, "argv", [str(tools_dir / "launch_integration_rhino.py"), "--rhino", str(rhino), "--model", str(model)])

    monkeypatch.delenv("RHINOBEYOND_DESKTOP_STOP_EVENT", raising=False)
    monkeypatch.setattr(launch_integration_rhino, "current_process_in_job", lambda: True)
    monkeypatch.setattr(direct_desktop_runtime, "run_desktop", lambda args, **kw: calls.append(("relay", args, kw)) or 0)
    with pytest.raises(SystemExit) as exited:
        launch_integration_rhino.main()
    assert exited.value.code == 0
    assert len(calls) == 1
    kind, relayed_args, relayed_kw = calls[0]
    assert kind == "relay"
    assert relayed_args == ["-B", "-E", "-X", "utf8", str((tools_dir / "launch_integration_rhino.py").resolve()),
                            "--rhino", str(rhino), "--model", str(model)]
    desktop_runtime._validate_args(relayed_args)
    assert relayed_kw["stdin"].read() == b""

    calls.clear()
    fake_proc = Mock(pid=4321, handle=99)
    monkeypatch.setattr(launch_integration_rhino, "launch_detached", lambda args, **kw: calls.append(("direct", args)) or fake_proc)
    monkeypatch.setattr(launch_integration_rhino, "process_identity_from_handle",
                        lambda pid, handle: {"pid": pid, "process_start_ticks": "123"})

    # Already inside the desktop relay: never recurse into run_desktop.
    monkeypatch.setenv("RHINOBEYOND_DESKTOP_STOP_EVENT", "Local\\RhinoBeyondDesktop-test")
    launch_integration_rhino.main()
    assert calls == [("direct", [str(rhino), "/nosplash", str(model)])]

    calls.clear()
    monkeypatch.delenv("RHINOBEYOND_DESKTOP_STOP_EVENT", raising=False)
    monkeypatch.setattr(launch_integration_rhino, "current_process_in_job", lambda: False)
    launch_integration_rhino.main()
    assert calls == [("direct", [str(rhino), "/nosplash", str(model)])]

    calls.clear()
    monkeypatch.setattr(launch_integration_rhino, "current_process_in_job", lambda: True)
    # Reject an unsaved model before handing execution to the desktop relay.
    model.unlink()
    with pytest.raises(SystemExit) as rejected:
        launch_integration_rhino.main()
    assert rejected.value.code == 2 and not calls




@pytest.mark.skipif(sys.platform != "win32", reason="Windows relay bootstrap")
def test_desktop_reader_connects_with_stale_pythonhome(monkeypatch, tmp_path):
    spawn = subprocess.Popen
    child = None
    token = "a" * 64

    def start_reader(args, **kwargs):
        nonlocal child
        script = base64.b64decode(args[-1]).decode("utf-16-le")
        encoded, = re.findall(r"FromBase64String\('([^']+)'\)", script)
        command = base64.b64decode(encoded).decode("utf-8")
        # Substitute CIM only: run the actual generated reader command.
        child = spawn(command, cwd=tmp_path, env={**os.environ, "PYTHONHOME": str(tmp_path)},
                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return subprocess.CompletedProcess(args, 0, b'{"ReturnValue":0,"ProcessId":123}')

    monkeypatch.setattr(desktop_runtime.subprocess, "run", start_reader)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(4)
        try:
            desktop_runtime._launch_reader(listener.getsockname()[1], token)
            with listener.accept()[0] as connection:
                connection.settimeout(4)
                assert connection.makefile("rb").read(len(token)) == token.encode("ascii")
                # End the reader before sending a payload or requesting a child.
        finally:
            if child is not None:
                if child.poll() is None:
                    child.terminate()
                child.communicate(timeout=5)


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
    $env:RHINOBEYOND_TEST_LAUNCH, [ref]$tokens, [ref]$errors)
if ($errors) { throw ($errors -join [Environment]::NewLine) }
$setup = $source.FindAll({
    param($node)
    $node -is [Management.Automation.Language.AssignmentStatementAst] -and
    $node.Extent.Text -match '^\$psi(?:=|\.(?!Arguments))'
}, $true) | ForEach-Object { $_.Extent.Text }
$config = @{rhino_exe = Join-Path $PSHOME 'powershell.exe'}
$project = @{project_dir = $env:RHINOBEYOND_TEST_PROJECT; model_path = 'fixture.3dm'; temp = $env:RHINOBEYOND_TEST_TEMP}
$folder = $env:RHINOBEYOND_TEST_PROJECT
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
            "RHINOBEYOND_TEST_LAUNCH": str(RUNTIME / "launch.ps1"),
            "RHINOBEYOND_TEST_PROJECT": str(tmp_path), "RHINOBEYOND_TEST_TEMP": str(project_temp),
        },
        capture_output=True, encoding="utf-8", timeout=15,
    )
    assert completed.returncode == 0, completed.stderr
    child_file, parent_temp = completed.stdout.splitlines()
    assert Path(child_file).is_file() and Path(child_file).parent == project_temp
    assert Path(parent_temp) == inherited
