"""Starts both services as real processes on free local ports."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("JWT_SECRET", "test-only-secret-not-used-outside-tests-0123456789")

from common import config  # noqa: E402,F401  (adds generated stubs to the path)
from common.auth import create_token  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(port, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open")


class System:
    def __init__(self):
        self.grpc_port, self.http_port = free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.http_port}"
        self.ws_url = f"ws://127.0.0.1:{self.http_port}/ws"
        self.env = {**os.environ, "GRPC_PORT": str(self.grpc_port), "GRPC_TIMEOUT": "1",
                    "CAPACITY_GRPC_TARGET": f"127.0.0.1:{self.grpc_port}"}
        self.b = None
        self.start_b()
        self.a = subprocess.Popen([sys.executable, "-m", "uvicorn", "booking_service.app:app",
                                   "--port", str(self.http_port), "--log-level", "warning"],
                                  cwd=ROOT, env=self.env)
        wait_for(self.http_port)

    def start_b(self):
        self.b = subprocess.Popen([sys.executable, "-m", "capacity_service.server"], cwd=ROOT, env=self.env)
        wait_for(self.grpc_port)

    def stop_b(self):
        self.b.kill()
        self.b.wait()

    def stop(self):
        self.a.kill()
        self.a.wait()
        self.stop_b()


@pytest.fixture(scope="session")
def system():
    running = System()
    yield running
    running.stop()


def auth(role="admin", **options):
    return {"Authorization": f"Bearer {create_token(role, **options)}"}


@pytest.fixture
def api(system):
    with httpx.Client(base_url=system.url, headers=auth(), timeout=10) as client:
        client.post("/admin/reset").raise_for_status()
        yield client
