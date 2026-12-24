"""TrueNAS 25.10, TLS transport and explicit per-object opt-in."""

import json
import os
import ssl
import time
import uuid
from urllib.parse import urlsplit
from websockets.sync.client import connect
from core import error

READS = {
    "pool.query": "name status healthy size allocated free",
    "disk.query": "name model size type",
    "pool.scrub.query": "pool_name enabled threshold",
    "sharing.smb.query": "name enabled",
    "app.query": "id name state upgrade_available",
    "pool.dataset.query": "id type",
}


def config():
    return {
        "connected": bool(os.getenv("TRUENAS_HOST") and os.getenv("TRUENAS_KEY")),
        "apps": [
            s.strip()
            for s in os.getenv("TRUENAS_MANAGE_APPS", "").split(",")
            if s.strip()
        ],
        "datasets": [
            s.strip()
            for s in os.getenv("TRUENAS_SNAPSHOT_DATASETS", "").split(",")
            if s.strip()
        ],
    }


def rpc(ws, method, *args):
    key = str(uuid.uuid4())
    ws.send(
        json.dumps(
            {"jsonrpc": "2.0", "id": key, "method": method, "params": list(args)}
        )
    )
    until = time.monotonic() + 10
    while time.monotonic() < until:
        response = json.loads(ws.recv(timeout=max(0.01, until - time.monotonic())))
        if response.get("id") != key:
            continue
        if response.get("error") or "result" not in response:
            raise ValueError("RPC")
        return response["result"]
    raise TimeoutError()


def request(action="status", target=""):
    cfg = config()
    if not cfg["connected"]:
        error("TrueNAS не настроен.", 503)
    if action != "status" and (
        action not in ("start", "stop", "snapshot")
        or target not in cfg["datasets" if action == "snapshot" else "apps"]
    ):
        error("Действие не разрешено конфигурацией.", 403)
    try:
        host = os.environ["TRUENAS_HOST"]
        url = urlsplit("wss://" + host)
        if (
            not url.hostname
            or url.username
            or url.password
            or url.path
            or url.query
            or url.fragment
        ):
            raise ValueError()
        sslctx = ssl.create_default_context(cafile=os.getenv("TRUENAS_CA") or None)
        with connect(
            f"wss://{host}/api/current",
            ssl=sslctx,
            proxy=None,
            open_timeout=6,
            close_timeout=2,
            max_size=8 * 1024 * 1024,
        ) as ws:
            if (
                rpc(ws, "auth.login_with_api_key", os.environ["TRUENAS_KEY"])
                is not True
            ):
                raise ValueError()
            if action == "snapshot":
                name = (
                    "mango-"
                    + time.strftime("%Y%m%d-%H%M%S", time.gmtime())
                    + "-"
                    + uuid.uuid4().hex[:5]
                )
                rpc(
                    ws,
                    "pool.snapshot.create",
                    {"dataset": target, "name": name, "recursive": False},
                )
                return {"message": "Запрошен снимок " + name}
            if action in ("start", "stop"):
                res = rpc(ws, "app." + action, target)
                return {
                    "message": "Команда принята"
                    + (" · задание " + str(res) if type(res) is int else "")
                }
            info = {**cfg, "unavailable": []}
            for method, fields in READS.items():
                try:
                    rows = rpc(ws, method, [], {"select": fields.split()})
                    info[method] = [{k: r.get(k) for k in fields.split()} for r in rows]
                except ValueError:
                    info["unavailable"].append(method)
            if len(info["unavailable"]) == len(READS):
                raise ValueError()
            return info
    except Exception:
        error(
            "TrueNAS не подтвердил запрос. Проверьте адрес, TLS, права и состояние сервера.",
            502,
        )
