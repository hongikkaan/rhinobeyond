"""Start an independent GUI process only after proving it escaped every job.

Windows may only partially break away from nested jobs. Create suspended, check
membership, then resume. A rejected child has never run or opened a document.
Existing Rhino processes and terminal containment settings are never changed.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
import subprocess


class StartupInfo(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
                ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD),
                ("width", w.DWORD), ("height", w.DWORD), ("columns", w.DWORD),
                ("rows", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
                ("show", w.WORD), ("reserved_size", w.WORD), ("reserved_bytes", ctypes.c_void_p),
                ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                 w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
                                 ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo)]
kernel.CreateProcessW.restype = w.BOOL
kernel.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, ctypes.POINTER(w.BOOL)]
kernel.IsProcessInJob.restype = w.BOOL
kernel.GetCurrentProcess.restype = w.HANDLE
kernel.ResumeThread.argtypes = [w.HANDLE]
kernel.ResumeThread.restype = w.DWORD
kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
kernel.TerminateProcess.restype = w.BOOL
kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
kernel.WaitForSingleObject.restype = w.DWORD
kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel.OpenProcess.restype = w.HANDLE
kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
kernel.GetExitCodeProcess.restype = w.BOOL
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.CloseHandle.restype = w.BOOL


def in_job(handle) -> bool:
    result = w.BOOL()
    if not kernel.IsProcessInJob(handle, None, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    return bool(result.value)


def current_process_in_job() -> bool:
    return in_job(kernel.GetCurrentProcess())


class IndependentProcess:
    def __init__(self, handle, pid):
        self.handle, self.pid, self.exit_code = handle, pid, None

    def poll(self):
        if self.handle is None:
            return self.exit_code
        state = kernel.WaitForSingleObject(self.handle, 0)
        if state == 258:  # WAIT_TIMEOUT
            return None
        if state != 0:
            raise ctypes.WinError(ctypes.get_last_error())
        code = w.DWORD()
        if not kernel.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.exit_code = code.value
        self.close()
        return self.exit_code

    def close(self):
        if self.handle is not None:
            kernel.CloseHandle(self.handle)
            self.handle = None

    def __del__(self):
        self.close()  # Releasing an observation handle never terminates Rhino.


def rhino_command_line(args: list[str], startup_script: str | None = None) -> str:
    if startup_script is None:
        return subprocess.list2cmdline(args)
    if not args or not startup_script or any(c in startup_script for c in '\"\r\n\0'):
        raise ValueError("Rhino startup script must be nonempty and contain no quotes or line breaks.")
    # Rhino parses /runscript from the raw Windows command line. Even a single
    # command needs literal quotes after '='; list2cmdline alone omits them or
    # backslash-escapes embedded quotes. Keep all switches before the model path.
    return (subprocess.list2cmdline(args[:1]) + ' /runscript="' + startup_script + '" '
            + subprocess.list2cmdline(args[1:]))


class _LaunchDeclined(RuntimeError):
    """Only a confirmed refusal permits a second launch method."""


def _launch_via_wmi(args: list[str], *, cwd: str, env: dict, startup_script: str | None = None) -> IndependentProcess:
    """Launch outside non-breakaway Windows Job Objects via CIM Win32_Process.Create."""
    cmdline = rhino_command_line(args, startup_script)
    ps_script = (
        "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        "-Arguments @{ CommandLine = $env:RB_WMI_CMD; CurrentDirectory = $env:RB_WMI_CWD }; "
        "if ($null -ne $r.ReturnValue -and $r.ReturnValue -ne 0 -and -not $r.ProcessId) "
        "{ Write-Output ('declined:' + $r.ReturnValue); exit 1 }; "
        "Write-Output $r.ProcessId"
    )
    sub_env = dict(env, RB_WMI_CMD=cmdline, RB_WMI_CWD=cwd)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            env=sub_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
            creationflags=flags,
        )
    except FileNotFoundError as exc:
        raise _LaunchDeclined(str(exc)) from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        if completed.returncode == 1 and detail.startswith("declined:") and detail[9:].isdigit():
            raise _LaunchDeclined(detail)
        raise RuntimeError(
            f"Win32_Process.Create outcome unknown ({completed.returncode}): {detail}. "
            "Open Rhino normally and use connect_01-list_up tool and connect_02-session tool instead."
        )
    lines = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
    if not lines or not lines[-1].isdigit() or int(lines[-1]) <= 0:
        raise RuntimeError(f"Win32_Process.Create returned unexpected output: {completed.stdout!r}")
    pid = int(lines[-1])
    handle = kernel.OpenProcess(0x00101000, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        raise RuntimeError(f"Launched Rhino PID {pid} via Win32_Process.Create, but OpenProcess failed ({error}).")
    if in_job(handle):
        kernel.CloseHandle(handle)
        raise RuntimeError(
            "Independent Rhino launch remains inside a parent job even via Win32_Process.Create. "
            "Open Rhino normally and use connect_01-list_up tool and connect_02-session tool instead."
        )
    return IndependentProcess(handle, pid)


def launch_detached(args: list[str], *, cwd: str, env: dict,
                    startup_script: str | None = None) -> IndependentProcess:
    # Prefer CIM Win32_Process.Create first so Rhino is parented to WmiPrvSE.exe
    # (outside both Job Objects and client/MCP parent-PID process trees that
    # tear down descendants on exit even when in_job is False).
    wmi_error: Exception | None = None
    try:
        return _launch_via_wmi(args, cwd=cwd, env=env, startup_script=startup_script)
    except _LaunchDeclined as exc:
        wmi_error = exc
    command = ctypes.create_unicode_buffer(rhino_command_line(args, startup_script))
    environment = ctypes.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(env.items())) + "\0\0")
    startup, process = StartupInfo(), ProcessInfo()
    startup.cb = ctypes.sizeof(startup)
    # DETACHED_PROCESS and no inherited handles keep MCP/ConPTY stdio private.
    # Rhino is a GUI application; its own interactive window remains visible.
    flags = 0x01000000 | 0x00000004 | 0x00000400 | 0x00000008
    if not kernel.CreateProcessW(args[0], command, None, None, False, flags,
                                 environment, cwd, ctypes.byref(startup), ctypes.byref(process)):
        error = ctypes.get_last_error()
        raise RuntimeError(
            f"Independent Rhino launch failed both Win32_Process.Create ({wmi_error}) and CreateProcessW ({error}); no Rhino was started. "
            "Open Rhino normally and use connect_01-list_up tool and connect_02-session tool instead."
        )
    resumed = False
    try:
        if in_job(process.process):
            raise RuntimeError(
                f"Independent Rhino launch failed Win32_Process.Create ({wmi_error}) and CreateProcessW remained inside a parent job. "
                "Open Rhino normally and use connect_01-list_up tool and connect_02-session tool instead."
            )
        if kernel.ResumeThread(process.thread) == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        resumed = True
        return IndependentProcess(process.process, process.pid)
    finally:
        kernel.CloseHandle(process.thread)
        if not resumed:
            # Only our newly created, still-suspended process is discarded. It
            # has executed no Rhino code and cannot contain user model changes.
            kernel.TerminateProcess(process.process, 1)
            kernel.WaitForSingleObject(process.process, 5000)
            kernel.CloseHandle(process.process)
