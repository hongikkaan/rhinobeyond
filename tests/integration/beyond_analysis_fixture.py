"""Route public beyond stdio to a real bound worker with simulated Rhino I/O."""
from functools import partial
import json
import os
from pathlib import Path
import sys

from rhinobeyond.bridge_transport import BridgeTransport
import beyond_host
from project import process_start_ticks, write_json

from bound_server_fixture import native_transport

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/runtime/beyond/tests"))
from offline_rhino import NoWatcher, OfflineRhino


class AnalysisRhino(OfflineRhino):
    async def request(self, action, **fields):
        binding = await super().request(action, **fields)
        if action == "attach":
            self.binding.update(attachment="beyond", port=5501, valid=True)
            write_json(self.binding["ready_path"], self.binding)
            return dict(self.binding)
        return binding


def serve():
    data = Path(os.environ["RHINOBEYOND_TEST_ROOT"])
    target = AnalysisRhino(data / "model", "analysis", os.getpid())
    target.advertisement["process_start_ticks"] = process_start_ticks(os.getpid())
    make_broker = partial(beyond_host.Broker, host_reader=lambda _: [target.advertisement],
                          control_factory=lambda _: target, watcher_factory=NoWatcher)
    beyond_host.SessionAdapter = partial(beyond_host.SessionAdapter, broker_factory=make_broker)
    parameters = beyond_host.StdioServerParameters

    def launch_worker(**settings):
        args = settings["args"]
        return parameters(**{**settings, "command": sys.executable,
                             "args": [*args[:2], __file__, *args[3:]]})

    beyond_host.StdioServerParameters = launch_worker
    beyond_host.main(data)


def worker():
    from external_worker import main

    session = Path(sys.argv[sys.argv.index("--session") + 1])
    binding = json.loads(session.read_text(encoding="utf-8"))
    BridgeTransport.__call__ = native_transport(Path(binding["model_path"]), binding["token"], session.parent)
    return main()


if __name__ == "__main__":
    if "--session" in sys.argv:
        raise SystemExit(worker())
    serve()
