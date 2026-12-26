# -*- coding: utf-8 -*-
"""Manage the document-bound Engine listener started by rhino_start.py."""
from __future__ import print_function

STICKY_KEY = "RhinoBeyond.extra_bridge"


def load_engine():
    import os
    from System.Reflection import Assembly

    # Both the storage lease and its listener use the Bridge installation's Engine.
    source = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dll = os.path.join(source, "rhp", "RhinoBeyondBridge", "plugin-runtime", "RhinoBeyond.Engine.dll")
    if not os.path.isfile(dll):
        raise RuntimeError("Committed RhinoBeyond runtime is missing: " + dll)
    return Assembly.LoadFrom(dll)


class BridgeManager(object):
    """Small lifecycle controller; backend injection permits regression tests."""

    def __init__(self, sticky, backend, startup_timeout=5.0, stop_timeout=2.0):
        self.sticky = sticky
        self.backend = backend
        self.startup_timeout = startup_timeout
        self.stop_timeout = stop_timeout

    def record(self):
        record = self.sticky.get(STICKY_KEY)
        if record is not None and (not isinstance(record, dict) or
                                  not all(k in record for k in ("port", "bridge", "phase"))):
            raise RuntimeError("Unknown bridge record. Restart Rhino; no record was discarded.")
        return record

    def healthy(self, record):
        running, alive = self.backend.state(record["bridge"])
        if not (running and alive and self.backend.listening(record["port"])):
            return False
        # Do not confuse another process's listener with this Rhino's listener.
        if self.backend.owners(record["port"]) != set([self.backend.pid]):
            return False
        running, alive = self.backend.state(record["bridge"])
        return bool(running and alive and self.backend.listening(record["port"]))

    def cleanup(self, record):
        """Do not lose the object while Stop() is still asynchronous."""
        record["phase"] = "cleanup_pending"
        self.backend.stop(record["bridge"])
        deadline = self.backend.now() + self.stop_timeout
        while True:
            _running, alive = self.backend.state(record["bridge"])
            if not alive:
                # A dead thread alone is insufficient if its socket remains open.
                still_owned = (self.backend.listening(record["port"]) and
                               self.backend.pid in self.backend.owners(record["port"]))
                if not still_owned:
                    if hasattr(self.backend, "dispose"):
                        self.backend.dispose(record["bridge"])
                    if self.sticky.get(STICKY_KEY) is record:
                        del self.sticky[STICKY_KEY]
                    return
            if self.backend.now() >= deadline:
                raise RuntimeError(
                    "Cleanup is still pending for port {0}. No new bridge was started. "
                    "Let Rhino return to idle before restarting the document session. "
                    "If it persists, save your work and restart this Rhino. "
                    "Stop() does NOT cancel already queued user code.".format(record["port"]))
            self.backend.sleep(0.05)

    def start(self, port):
        if not 1024 <= port <= 65535 or port == 5000:
            raise ValueError("Use a port from 1024 to 65535, excluding 5000.")
        old = self.record()
        if old is not None:
            if old["phase"] != "cleanup_pending" and self.healthy(old):
                old["phase"] = "running"
                if old["port"] == port:
                    return "already_running"
                raise RuntimeError(
                    "This Rhino has a live document bridge on {0}. Close its document session. "
                    "For parallel work use a DIFFERENT Rhino.exe.".format(old["port"]))
            # Retry only after the previous asynchronous startup has been cleaned up.
            self.cleanup(old)

        if self.backend.listening(port):
            raise RuntimeError("Port {0} is already listening. Choose another port; no process was killed.".format(port))
        bridge = self.backend.create(port)
        record = {"port": port, "bridge": bridge, "phase": "starting"}
        # Keep a reference for cleanup, NOT a claim of successful startup.
        self.sticky[STICKY_KEY] = record
        try:
            self.backend.start(bridge)
            deadline = self.backend.now() + self.startup_timeout
            while True:
                running, alive = self.backend.state(bridge)
                if not running or not alive:
                    raise RuntimeError("The listener stopped before startup was confirmed.")
                if self.backend.listening(port):
                    if self.healthy(record):
                        record["phase"] = "running"
                        return "started"
                    raise RuntimeError("Listener ownership/state does not match this Rhino; startup was not confirmed.")
                if self.backend.now() >= deadline:
                    raise RuntimeError("Timed out waiting for the extra listener to bind.")
                self.backend.sleep(0.05)
        except BaseException as error:
            try:
                self.cleanup(record)
            except BaseException as cleanup_error:
                raise RuntimeError("Startup failed: {0}\nRecovery: {1}".format(error, cleanup_error))
            raise


class RhinoBackend(object):
    def __init__(self, session_path, token, model_path, document_serial):
        import System
        from System.Diagnostics import Process, Stopwatch
        from System.Net.NetworkInformation import IPGlobalProperties
        self.System = System
        self.Process = Process
        self.IPGlobalProperties = IPGlobalProperties
        self.pid = int(Process.GetCurrentProcess().Id)
        self.clock = Stopwatch.StartNew()
        self.session_path = session_path
        self.token = token
        self.model_path = model_path
        self.document_serial = document_serial

    def now(self):
        return self.clock.Elapsed.TotalSeconds

    def sleep(self, seconds):
        # Bounded waits; deliberately no RhinoApp.Wait()/event pumping or recursive callbacks.
        self.System.Threading.Thread.Sleep(int(seconds * 1000))

    def listening(self, port):
        endpoints = self.IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners()
        return any(int(ep.Port) == port for ep in endpoints)

    def owners(self, port):
        """Query OS metadata only. Never connect to or send C# through the bridge."""
        import os
        import base64
        command = (
            "$ErrorActionPreference='Stop'; try { "
            "Get-NetTCPConnection -State Listen -ErrorAction Stop | "
            "Where-Object { $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq %d } | "
            "ForEach-Object { [Console]::Out.WriteLine($_.OwningProcess) }; exit 0 "
            "} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }" % port)
        encoded = base64.b64encode(command.encode("utf-16le"))
        if not isinstance(encoded, str):
            encoded = encoded.decode("ascii")
        executable = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                  "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        info = self.System.Diagnostics.ProcessStartInfo()
        info.FileName = executable
        info.Arguments = "-NoLogo -NoProfile -NonInteractive -EncodedCommand " + encoded
        info.UseShellExecute = False
        info.CreateNoWindow = True
        info.RedirectStandardOutput = True
        info.RedirectStandardError = True
        process = self.Process.Start(info)
        try:
            # Drain both pipes asynchronously to avoid a pipe-buffer deadlock.
            stdout = process.StandardOutput.ReadToEndAsync()
            stderr = process.StandardError.ReadToEndAsync()
            if not process.WaitForExit(10000):
                process.Kill()  # Only this diagnostic child, NEVER Rhino or a port owner.
                raise RuntimeError("OS ownership query timed out. Startup is NOT confirmed.")
            if process.ExitCode != 0:
                raise RuntimeError("Cannot inspect TCP ownership: " + str(stderr.Result).strip())
            text = str(stdout.Result).strip()
            return set(int(line.strip()) for line in text.splitlines() if line.strip())
        finally:
            process.Dispose()

    def create(self, port):
        assembly = load_engine()
        kind = assembly.GetType("RhinoBeyond.Engine.BoundBridge", True)
        arguments = self.System.Array[self.System.Object]([
            self.System.Int32(port), self.session_path, self.token, self.model_path,
            self.System.UInt32(self.document_serial)])
        return self.System.Activator.CreateInstance(kind, arguments)

    def state(self, bridge):
        return bool(bridge.IsRunning), bool(bridge.IsAlive or bridge.Pending)

    def start(self, bridge):
        bridge.Start()

    def stop(self, bridge):
        bridge.Stop()

    def dispose(self, bridge):
        bridge.Dispose()
