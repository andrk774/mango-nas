"""Opt-in integration test. Uses two isolated, disposable Docker containers."""

from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from unittest.mock import patch
import httpx
import hostctl as host


def docker(*args, **kwargs):
    return subprocess.check_output(["docker", *args], text=True, **kwargs).strip()


def available(url):
    for i in range(70):
        try:
            r = httpx.get(url, trust_env=False, timeout=2)
            if r.status_code == 200:
                return r
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Нет ответа от контейнера")


def run(root):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    host.APPS["tools"]["port"] = port
    host.PREFIX = "mango-check-" + secrets.token_hex(8) + "-"
    app = host.PREFIX + "tools"
    assert host.app_state("tools") == "missing"
    host.ENV = root / ".env"
    host.SMART = root / "smart.json"
    host.setup()
    panel = docker(
        "run",
        "-d",
        "--rm",
        "--env-file",
        str(host.ENV),
        "--tmpfs",
        "/tmp",
        "--read-only",
        "-e",
        "NAS_HOME=/tmp/test",
        "-p",
        "127.0.0.1::8440",
        "mango-nas:0.2.1",
    )
    try:
        where = docker("port", panel, "8440/tcp")
        base = "http://" + where
        with host.ENV.open("a") as f:
            f.write("NAS_PORT=" + where.split(":")[1] + "\n")
        available(base + "/health")
        pw = secrets.token_urlsafe(20)
        docker(
            "exec",
            "-i",
            panel,
            "python",
            "manage.py",
            "admin",
            "--stdin",
            input=pw + "\n",
        )
        with httpx.Client(
            base_url=base, headers={"X-Mango": "1"}, trust_env=False
        ) as client:
            client.post(
                "/api/login", json={"name": "admin", "password": pw}
            ).raise_for_status()
            host.sync()
            for action, expected in [
                ("install", "running"),
                ("stop", "stopped"),
                ("start", "running"),
            ]:
                client.post(
                    "/api/store", json={"app": "tools", "action": action}
                ).raise_for_status()
                host.sync()
                state = client.get("/api/status").json()["host"]
                assert (
                    state["report"]["apps"]["tools"] == expected
                    and state["commands"][0]["state"] == "done"
                ), state["commands"]
                if expected == "running":
                    assert (
                        "<title>IT Tools" in available(f"http://127.0.0.1:{port}").text
                    )
                print("PASS IT-Tools", action, expected)
    finally:
        if host.app_state("tools") in {"running", "stopped", "error"}:
            owner = docker(
                "inspect",
                "--format",
                '{{index .Config.Labels "ru.mango.nas.app"}}',
                app,
            )
            if owner == "tools":
                docker("container", "rm", "-f", app)
        docker("stop", panel)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root, patch.dict(host.APPS["tools"]):
        run(Path(root))
