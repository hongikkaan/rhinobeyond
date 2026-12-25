from contextlib import closing
from http.client import HTTPConnection
import socket
import struct
import sys
import threading

import pytest

from dashboard.server import DashboardServer


@pytest.mark.parametrize("partial", [b"", b"GET /", b"GET / HTTP/1.1\r\nHost: "])
def test_reset_during_request_does_not_print_traceback(partial, capsys):
    with DashboardServer() as server:
        server.timeout = 3
        with socket.create_connection(server.server_address, timeout=3) as client:
            peer, address = server.get_request()
            peer.settimeout(3)
            worker = threading.Thread(target=server.process_request_thread, args=(peer, address))
            worker.start()
            if partial:
                client.sendall(partial)
            # Abort the TCP connection instead of sending an orderly EOF.
            layout = "HH" if sys.platform == "win32" else "ii"
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(layout, 1, 0))
        worker.join(5)
        assert not worker.is_alive()
        assert capsys.readouterr().err == ""

        with closing(HTTPConnection(*server.server_address, timeout=3)) as connection:
            connection.request("GET", "/api/schema", headers={"X-Dashboard-Token": server.token})
            server.handle_request()
            with connection.getresponse() as response:
                assert response.status == 200
                response.read()
