#!/usr/bin/env python3
"""Root-owned, local-only helper for dedicated Debian 13 machines."""

import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import urllib.request
from catalog import APPS, TRANSITIONS
import native as n

BASE = Path(__file__).resolve().parent
SMART = n.CONFIG / "smart.json"
ENV = BASE / ".env"
PREFIX = "mango-store-"
OWNER = "ru.mango.nas.app"


def setup():
    if ENV.is_symlink():
        raise ValueError("Проверьте файл настроек")
    data = ENV.read_text() if ENV.exists() else ""
    if any(
        x.strip().startswith("NAS_AGENT_TOKEN=") and x.split("=", 1)[1].strip()
        for x in data.splitlines()
    ):
        raise ValueError("Ключ уже задан")
    data = "\n".join(
        x for x in data.splitlines() if not x.strip().startswith("NAS_AGENT_TOKEN=")
    )
    n.replace(ENV, data + "\nNAS_AGENT_TOKEN=" + secrets.token_urlsafe(42) + "\n")


def app_state(key):
    name = PREFIX + key
    try:
        if not n.call("docker", "ps", "-aq", "--filter", "name=^/" + name + "$"):
            return "missing"
        info = json.loads(n.call("docker", "container", "inspect", name))[0]
        config = info["Config"]
        if (
            info["Name"] != "/" + name
            or (config["Labels"] or {}).get(OWNER) != key
            or config["Image"] != APPS[key]["image"]
        ):
            return "conflict"
        return {"running": "running", "exited": "stopped", "created": "stopped"}.get(
            info["State"]["Status"], "error"
        )
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
        return "error"


def run_app(key, action):
    if (
        key not in APPS
        or action not in TRANSITIONS.values()
        or TRANSITIONS.get(app_state(key)) != action
    ):
        raise ValueError("Недопустимый переход")
    app = APPS[key]
    name = PREFIX + key
    if action == "install":
        cmd = [
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "--label",
            OWNER + "=" + key,
            "--restart",
            "unless-stopped",
            "--security-opt",
            "no-new-privileges:true",
            "--pids-limit",
            "512",
            "--log-opt",
            "max-size=10m",
            "--log-opt",
            "max-file=3",
            "-p",
            f"127.0.0.1:{app['port']}:{app['inside']}",
        ]
        if app["volume"]:
            cmd += ["--mount", "type=volume,src=" + name + ",dst=" + app["volume"]]
        if app.get("local"):
            # Local administrator-provided image only. Never fall back to a registry.
            label = n.call(
                "docker",
                "image",
                "inspect",
                "--format",
                '{{index .Config.Labels "ru.mango.workspace"}}',
                app["image"],
            )
            if label != app["image"].split(":")[-1]:
                raise ValueError("Проверьте локальный образ Mango AI Workspace")
            cmd += [
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,nodev,size=32m",
                "--memory=384m",
            ]
        cmd.append(app["image"])
    else:
        cmd = ["docker", action, name]
    subprocess.run(cmd, check=True, timeout=600, stdout=subprocess.DEVNULL)
    return app_state(key) == ("stopped" if action == "stop" else "running")


def drives():
    return json.loads(SMART.read_text()) if SMART.exists() else {}


def save(rows):
    n.CONFIG.mkdir(0o700, exist_ok=True)
    n.replace(SMART, json.dumps(rows))


def smart_add(args):
    disk = n.device(args.device)
    data = drives()
    if len(data) >= 16 or disk["serial"] in [d["serial"] for d in data.values()]:
        raise ValueError("Диск уже добавлен или достигнут лимит 16")
    smart_read(args.device)
    print(
        args.device,
        disk["serial"],
        "Короткий тест по воскресеньям с 02:00, длинный в первый день месяца с 03:00",
    )
    if args.apply:
        n.confirm("SMART " + disk["serial"])
        data[args.device] = {"serial": disk["serial"]}
        save(data)


def smart_remove(args):
    data = drives()
    if args.device not in data:
        raise ValueError("Диск не настроен")
    serial = data[args.device]["serial"]
    print("Отключение расписания SMART", args.device, serial)
    if args.apply:
        n.confirm("STOP " + serial)
        del data[args.device]
        save(data)


def smart_read(path):
    cmd = subprocess.run(
        ["smartctl", "-a", "-j", path], capture_output=True, timeout=10
    )
    if cmd.returncode & 3:
        raise ValueError("SMART недоступен")
    return json.loads(cmd.stdout)


def schedule(dt):
    if dt.day == 1:
        return "long" if dt.hour >= 3 else None
    if dt.weekday() == 6 and dt.hour >= 2:
        return "short"
    return None


def poll_disks():
    rows = drives()
    out = []
    dt = datetime.now()
    for path, entry in rows.items():
        row = {"id": Path(path).name, "last": entry.get("last", "")}
        out.append(row)
        try:
            if entry["serial"] != n.device(path)["serial"]:
                raise ValueError("Серийный номер изменился")
            info = smart_read(path)
            status = (
                info.get("ata_smart_data", {}).get("self_test", {}).get("status", {})
            )
            result = (
                info.get("ata_smart_self_test_log", {})
                .get("standard", {})
                .get("table", [])
            )
            row.update(
                temp=info.get("temperature", {}).get("current"),
                passed=info.get("smart_status", {}).get("passed"),
                result=status.get("string")
                or (result[0].get("status", {}).get("string") if result else None),
            )
            test = schedule(dt)
            date = dt.date().isoformat()
            if test and entry.get("attempt") != date:
                # Mark dispatch before I/O. Never replay after an ambiguous timeout.
                entry.update(attempt=date, last=f"{date} {test} · нет подтверждения")
                save(rows)
                r = subprocess.run(
                    ["smartctl", "-t", test, path], timeout=15, capture_output=True
                )
                success = r.returncode >= 0 and not r.returncode & 7
                entry["last"] = row["last"] = f"{date} {test} · " + (
                    "запущен" if success else "не принят"
                )
                save(rows)
        except (ValueError, OSError, KeyError, subprocess.SubprocessError):
            row["error"] = True
    return out


def cached_disks():
    # Keep frequent queue polling independent of the mechanical disks.
    cache = Path("/run/mango-smart.json")
    import time

    if (
        cache.is_file()
        and SMART.exists()
        and cache.stat().st_mtime > SMART.stat().st_mtime
        and 0 <= time.time() - cache.stat().st_mtime < 900
    ):
        try:
            return json.loads(cache.read_text())
        except ValueError:
            pass
    data = poll_disks()
    if data:
        n.replace(cache, json.dumps(data))
    return data


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def sync():
    disk_report = cached_disks()
    config = dict(
        line.split("=", 1)
        for line in ENV.read_text().splitlines()
        if line.startswith(("NAS_AGENT_TOKEN=", "NAS_PORT="))
    )
    token = config["NAS_AGENT_TOKEN"]
    port = int(config.get("NAS_PORT") or 18440)
    if not re.fullmatch("[a-zA-Z0-9_-]{40,100}", token) or not 1 <= port <= 65535:
        raise ValueError("Проверьте настройки агента")
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def send(**fields):
        report = dict(
            apps={key: app_state(key) for key in APPS},
            disks=disk_report,
            shares=[p.stem[6:] for p in Path("/etc/exports.d").glob("mango_*.exports")][
                :100
            ],
            **fields,
        )
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/agent",
            data=json.dumps(report).encode(),
            headers={
                "X-Mango": "1",
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
            },
        )
        with client.open(req, timeout=10) as f:
            return json.loads(f.read(8192))

    job = send()
    if job:
        ok = False
        try:
            ok = run_app(job["app"], job["action"])
        finally:
            send(done=job["id"], ok=ok)


def main():
    p = argparse.ArgumentParser()
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    commands.add_parser("sync")
    pool = commands.add_parser("pool")
    pool.add_argument("layout", choices=n.LAYOUTS)
    pool.add_argument("name")
    pool.add_argument("devices", nargs="+")
    share = commands.add_parser("share")
    share.add_argument("name")
    share.add_argument("lan")
    disk = commands.add_parser("smart-add")
    disk.add_argument("device")
    remove = commands.add_parser("smart-remove")
    remove.add_argument("device")
    for command in (disk, remove, share, pool):
        command.add_argument("--apply", action="store_true")
    args = p.parse_args()
    if getattr(args, "apply", True):
        if os.geteuid() != 0:
            raise ValueError("Нужна локальная консоль root")
        lock = Path("/run/mango-host.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.command == "setup":
        setup()
    elif args.command == "sync":
        sync()
    elif args.command == "pool":
        n.pool(args)
    elif args.command == "share":
        n.share(args)
    elif args.command == "smart-add":
        smart_add(args)
    elif args.command == "smart-remove":
        smart_remove(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print("Ошибка Mango NAS:", exc, file=sys.stderr)
        sys.exit(1)
