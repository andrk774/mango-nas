"""Persistent single consumer, integrity-checked ZIP64 archives, additive restores."""

import hashlib
import os
import re
import secrets
import shutil
import zipfile
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
import core as m
import vault as v
from core import audit, db, now, error


def tomorrow():
    return int(
        (datetime.now(timezone.utc) + timedelta(days=1))
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )


def enqueue(c, actor, slug, kind="backup", source=None, automatic=False):
    if not c.execute("SELECT 1 FROM shares WHERE slug=?", (slug,)).fetchone():
        error("Папка не найдена.", 404)
    if c.execute(
        "SELECT 1 FROM jobs WHERE slug=? AND state IN ('queued','running')", (slug,)
    ).fetchone():
        if automatic:
            return
        error("Дождитесь завершения задания.", 409)
    key = secrets.token_hex(16)
    c.execute(
        "INSERT INTO jobs(id,slug,kind,actor,state,created,source,automatic) VALUES(?,?,?,?,'queued',?,?,?)",
        (key, slug, kind, actor, now(), source, automatic),
    )
    return key


def source(c, key):
    r = c.execute(
        "SELECT * FROM jobs WHERE kind='backup' AND id=? AND state='done'", (key,)
    ).fetchone()
    if not r:
        error("Копия не найдена.", 404)
    return dict(r)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def archive(job):
    slug = job["slug"]
    name = (
        slug
        + "-"
        + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        + "-"
        + job["id"][:10]
        + ".zip"
    )
    tmp = m.BACK / ("." + job["id"] + ".part")
    try:
        with v.lock(slug):
            root = v.resolve(slug)
            v.free_for(m.BACK, v.usage(slug)["used"])
            with zipfile.ZipFile(
                tmp, "x", allowZip64=True, strict_timestamps=False
            ) as z:
                for path, e in v.walk(root):
                    if e["dir"]:
                        z.mkdir(path + "/")
                    else:
                        v.free_for(m.BACK, e["bytes"])
                        z.write(root / path, path)
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:
                error("Ошибка проверки архива.")
        result = (name, checksum(tmp), tmp.stat().st_size, "Проверено")
        with tmp.open("rb") as f:
            os.fsync(f.fileno())
        tmp.rename(m.BACK / name)
        return result
    finally:
        tmp.unlink(missing_ok=True)


def read_copy(job):
    with db() as c:
        src = source(c, job["source"])
    path = m.BACK / src["file"]
    v.safe(path)
    if checksum(path) != src["digest"]:
        error("Контрольная сумма не совпадает. Копия повреждена.")
    if job["kind"] == "verify":
        return None, None, None, "SHA-256 совпадает"
    tmp = m.DATA / ".incoming" / job["id"]
    slug = src["slug"]
    name = (
        "Восстановлено-"
        + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        + "-"
        + job["id"][:5]
    )
    with v.lock(slug), zipfile.ZipFile(path) as z:
        with db() as c:
            share = dict(
                c.execute("SELECT * FROM shares WHERE slug=?", (slug,)).fetchone()
            )
        size = sum(f.file_size for f in z.infolist())
        v.quota(share, size)
        v.free_for(m.DATA, size)
        target = v.unused(slug, name)
        tmp.mkdir(0o700)
        try:
            for obj in z.infolist():
                rel = obj.filename.removesuffix("/")
                if not rel:
                    error("Пустое имя в копии.")
                v.parts(v.join(name, rel))
                out = tmp.joinpath(*v.parts(rel))
                if obj.is_dir():
                    out.mkdir(exist_ok=True, parents=True)
                else:
                    out.parent.mkdir(exist_ok=True, parents=True)
                    with z.open(obj) as inp, out.open("xb") as dest:
                        shutil.copyfileobj(inp, dest, 1024 * 512)
            tmp.rename(target)
            v.invalidate(slug)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)
    return None, None, None, name


def tick():
    with db(True) as c:
        for r in c.execute(
            "SELECT slug FROM shares WHERE daily=1 AND next<=?", (now(),)
        ).fetchall():
            key = enqueue(c, "Система", r[0], automatic=True)
            if key:
                c.execute("UPDATE shares SET next=? WHERE slug=?", (tomorrow(), r[0]))
        row = c.execute(
            "SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not row:
            return
        job = dict(row)
        c.execute("UPDATE jobs SET state='running' WHERE id=?", (job["id"],))
    try:
        result = archive(job) if job["kind"] == "backup" else read_copy(job)
        state = "done"
    except Exception as e:
        state = "failed"
        result = (
            None,
            None,
            None,
            e.detail
            if isinstance(e, HTTPException)
            else "Ошибка диска или архива. Проверьте место и права.",
        )
    with db(True) as c:
        c.execute(
            "UPDATE jobs SET state=?,done=?,file=?,digest=?,size=?,detail=? WHERE id=?",
            (state, now(), *result, job["id"]),
        )
        label = {
            "backup": "Резервная копия",
            "restore": "Восстановление",
            "verify": "Проверка копии",
        }[job["kind"]]
        audit(
            c,
            job["actor"],
            label if state == "done" else "Ошибка задания",
            job["slug"],
            result[0] or result[3],
        )


def worker(stop):
    import logging

    while not stop.wait(1):
        try:
            tick()
        except Exception:
            logging.error("Не удалось выполнить цикл резервного копирования.")


def recover():
    # The caller holds the exclusive instance lock and has not started serving.
    incoming = m.DATA / ".incoming"
    for item in incoming.iterdir():
        if (
            re.fullmatch("[a-f0-9]{32}", item.name)
            and not item.is_symlink()
            and item.is_file()
        ):
            item.unlink(missing_ok=True)
    with db(True) as c:
        for job in c.execute(
            "SELECT id,kind FROM jobs WHERE state='running'"
        ).fetchall():
            if not re.fullmatch("[a-f0-9]{32}", job["id"]):
                continue
            if job["kind"] == "backup":
                fragment = m.BACK / ("." + job["id"] + ".part")
                if not fragment.is_symlink() and fragment.is_file():
                    fragment.unlink(missing_ok=True)
            elif job["kind"] == "restore":
                folder = incoming / job["id"]
                if not folder.is_symlink() and folder.is_dir():
                    shutil.rmtree(folder)
        c.execute(
            "UPDATE jobs SET state='failed',done=?,detail='Работа прервана перезапуском' WHERE state='running'",
            (now(),),
        )
