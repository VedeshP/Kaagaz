"""Start govapi + MCP server as subprocesses on spare ports (shared by end-to-end tests)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(url: str, proc: subprocess.Popen, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{url}: process exited with {proc.returncode}")
        try:
            httpx.get(url, timeout=1)
            return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise TimeoutError(url)


@contextmanager
def running_stack(workdir: Path, poll: float = 1.0, extra_env: dict | None = None):
    """Yields {"gov", "mcp", "logs"}; govapi uses a fresh database in `workdir`."""
    gov_port, mcp_port = free_port(), free_port()
    gov_url = f"http://127.0.0.1:{gov_port}"
    env = os.environ | {
        "GOVAPI_DB": str(workdir / "govapi.db"), "GOVAPI_URL": gov_url, "MCP_PORT": str(mcp_port),
        "KAAGAZ_POLL_SECONDS": str(poll), "PYTHONIOENCODING": "utf-8",
    } | (extra_env or {})
    logs = workdir / "logs"
    logs.mkdir(exist_ok=True)
    procs = []
    try:
        gov = subprocess.Popen([sys.executable, "-m", "uvicorn", "govapi.main:app", "--port", str(gov_port)],
                               cwd=ROOT, env=env, stdout=open(logs / "gov.log", "w"), stderr=subprocess.STDOUT)
        procs.append(gov)
        wait_for(f"{gov_url}/health", gov)
        mcp = subprocess.Popen([sys.executable, "-m", "mcp_server"], cwd=ROOT, env=env,
                               stdout=open(logs / "mcp.log", "w"), stderr=subprocess.STDOUT)
        procs.append(mcp)
        wait_for(f"http://127.0.0.1:{mcp_port}/mcp", mcp)
        yield {"gov": gov_url, "mcp": f"http://127.0.0.1:{mcp_port}/mcp", "logs": logs}
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


def dump_logs(logs: Path) -> None:
    for name in ("gov.log", "mcp.log"):
        path = logs / name
        if path.exists():
            print(f"----- {name} -----\n" + path.read_text(errors="replace")[-3000:])
