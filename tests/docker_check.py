"""Run the browser suite in a new, disposable container. No mounts or real account data."""

import subprocess
import secrets
import time
import httpx
from browser import run

if __name__ == "__main__":
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "NAS_HOME=/tmp/mango",
            "-p",
            "127.0.0.1::8440",
            "mango-nas:0.2.1",
        ],
        text=True,
    ).strip()
    try:
        url = (
            "http://"
            + subprocess.check_output(
                ["docker", "port", container, "8440/tcp"], text=True
            ).strip()
        )
        for _ in range(90):
            try:
                if httpx.get(url + "/health", trust_env=False, timeout=2).is_success:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Container not ready")
        pw = secrets.token_urlsafe(16)
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                container,
                "python",
                "manage.py",
                "admin",
                "--sample",
                "--stdin",
            ],
            input=pw,
            text=True,
            check=True,
        )
        run(url, pw)
    finally:
        subprocess.run(
            ["docker", "stop", container], check=True, stdout=subprocess.DEVNULL
        )
