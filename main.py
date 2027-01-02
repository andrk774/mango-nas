import ecosystem
import extensions
import os
import shutil
import threading
import time
import fcntl
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, Response, Depends
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
import copies
import dav
import core as m
import vault as v
import remote
from core import db, error, audit, now


@asynccontextmanager
async def lifespan(app):
    os.umask(0o077)
    m.setup()
    with (m.STATE / "server.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        copies.recover()
        stop = threading.Event()
        thread = threading.Thread(target=copies.worker, args=(stop,), daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(4)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(extensions.router)
app.include_router(ecosystem.router)
app.mount("/static", StaticFiles(directory=m.BASE / "public"), name="static")
app.add_api_route("/dav", dav.serve, methods=dav.METHODS)
app.add_api_route("/dav/{resource:path}", dav.serve, methods=dav.METHODS)


@app.middleware("http")
async def guard(request: Request, next_call):
    p = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        try:
            bad = (
                origin
                and urlsplit(origin).netloc.lower()
                != request.headers.get("host", "").lower()
            )
        except ValueError:
            bad = True
        if (
            bad
            or request.headers.get("sec-fetch-site") == "cross-site"
            or (p.startswith("/api/") and request.headers.get("x-mango") != "1")
        ):
            return JSONResponse({"detail": "Проверьте адрес панели."}, 403)
        if request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdigit() or int(size) > 65536:
                return JSONResponse({"detail": "Слишком большой запрос."}, 413)
    r = await next_call(request)
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:"
    )
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store"
    return r


@app.exception_handler(RequestValidationError)
async def invalid(request, e):
    return JSONResponse({"detail": "Проверьте поля и длину значений."}, 422)


@app.exception_handler(OSError)
async def disk_error(request, e):
    return JSONResponse(
        {"detail": "Операция с хранилищем не выполнена. Проверьте место и права."}, 507
    )


def member(request: Request):
    return m.current(request)


def admin(user=Depends(member)):
    if not user["admin"]:
        error("Требуются права администратора.", 403)
    return user


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Payload):
    name: str = Field(max_length=32)
    password: str = Field(max_length=128)


@app.get("/")
def index():
    return FileResponse(m.BASE / "index.html")


@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT 1 FROM shares LIMIT 1")
    if not all(p.is_dir() for p in (m.DATA, m.STATE, m.BACK)):
        error("Проверьте тома.", 503)
    return {"status": "ok", "version": "0.2.1"}


@app.post("/api/login")
def login(d: Login, request: Request, response: Response):
    token = m.login(d.name.lower().strip(), d.password, request.client.host)
    response.set_cookie(
        m.COOKIE,
        token,
        httponly=True,
        secure=m.SECURE,
        samesite="strict",
        max_age=43200,
    )
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with db(True) as c:
        c.execute(
            "DELETE FROM sessions WHERE hash=?",
            (m.digest(request.cookies.get(m.COOKIE, "")),),
        )
    response.delete_cookie(m.COOKIE)
    return {"ok": True}


class Password(Payload):
    old: str
    password: str


@app.post("/api/password")
def password(d: Password, user=Depends(member)):
    with db() as c:
        old = c.execute(
            "SELECT pass FROM users WHERE name=?", (user["name"],)
        ).fetchone()[0]
    if not m.hmac.compare_digest(m.secret(d.old, old[:32]), old):
        error("Проверьте действующий пароль.", 403)
    new = m.secret(d.password)
    with db(True) as c:
        if not c.execute(
            "UPDATE users SET pass=?,dav=NULL WHERE name=? AND pass=?",
            (new, user["name"], old),
        ).rowcount:
            error("Повторите вход.", 401)
        c.execute("DELETE FROM sessions WHERE name=?", (user["name"],))
        audit(c, user["name"], "Пароль изменён")
    return {"ok": True}


@app.post("/api/key/{action}")
def key(action: Literal["renew", "revoke"], user=Depends(member)):
    raw = m.token() if action == "renew" else None
    with db(True) as c:
        m.revalidate(c, user)
        c.execute(
            "UPDATE users SET dav=? WHERE name=?",
            (m.digest(raw) if raw else None, user["name"]),
        )
        audit(c, user["name"], "Ключ WebDAV создан" if raw else "Ключ WebDAV отозван")
    return {"key": raw}


def status_disk(path):
    r = shutil.disk_usage(path)
    return {"total": r.total, "used": r.total - r.free, "free": r.free}


@app.get("/api/status")
def status(user=Depends(member)):
    shares = m.visible(user)
    for s in shares:
        try:
            s.update(v.summary(s["slug"]))
        except (OSError, m.HTTPException):
            s.update(used=None, files=None)
    with db() as c:
        events = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM events WHERE ? OR (name=? AND (slug IS NULL OR slug IN (SELECT slug FROM access WHERE name=?))) ORDER BY id DESC LIMIT 150",
                (user["admin"], user["name"], user["name"]),
            )
        ]
        extra = {}
        if user["admin"]:
            volume = status_disk(m.DATA)
            data_device = m.DATA.stat().st_dev
            try:
                backup_volume = status_disk(m.BACK)
                same_device = data_device == m.BACK.stat().st_dev
            except OSError:
                # Missing backup metadata must not hide primary storage or job history.
                backup_volume = same_device = None
            extra = dict(
                volume=volume,
                backupVolume=backup_volume,
                sameDevice=same_device,
                remote=remote.config(),
                host=extensions.status(c),
                jobs=[
                    dict(r)
                    for r in c.execute(
                        "SELECT * FROM jobs ORDER BY rowid DESC LIMIT 200"
                    )
                ],
                trash=[
                    dict(r)
                    for r in c.execute("SELECT * FROM trash ORDER BY rowid DESC")
                ],
                users=[
                    {
                        **dict(r),
                        "access": dict(
                            c.execute(
                                "SELECT slug,mode FROM access WHERE name=?",
                                (r["name"],),
                            )
                        ),
                    }
                    for r in c.execute(
                        "SELECT name,enabled,admin,created,dav IS NOT NULL AS has_dav FROM users ORDER BY admin DESC,name"
                    )
                ],
            )
    return dict(
        server=m.TITLE,
        user={k: user[k] for k in ("name", "admin", "has_dav")},
        uptime=int(time.monotonic() - m.START),
        shares=shares,
        events=events,
        limit=m.LIMIT,
        time=now(),
        **extra,
    )


class Share(Payload):
    slug: str
    title: str = Field(min_length=1, max_length=60)
    color: str = "teal"
    icon: str = "Folder"
    quota: int = Field(default=0, ge=0, le=2**60)


@app.post("/api/shares")
def create_share(d: Share, user=Depends(admin)):
    v.create_share(user["name"], d.slug, d.title, d.color, d.icon, d.quota)
    return {"ok": True}


class Settings(Payload):
    quota: int = Field(ge=0, le=2**60)
    daily: bool


@app.post("/api/shares/{slug}")
def settings(slug: str, d: Settings, user=Depends(admin)):
    with v.lock(slug), db(True) as c:
        current = m.role(c, user, slug, True)
        if d.quota and v.usage(slug)["used"] > d.quota:
            error("Уже занято больше выбранного лимита.", 409)
        c.execute(
            "UPDATE shares SET quota=?,daily=?,next=? WHERE slug=?",
            (
                d.quota,
                int(d.daily),
                (current["next"] if current["daily"] else copies.tomorrow())
                if d.daily
                else 0,
                slug,
            ),
        )
        audit(c, user["name"], "Настройки папки", slug)
    return {"ok": True}


class Account(Payload):
    name: str
    password: str = ""
    enabled: bool = True
    access: dict[str, Literal["ro", "rw"]]
    create: bool = False


@app.post("/api/users")
def account(d: Account, user=Depends(admin)):
    m.validate_id(d.name)
    secret = m.secret(d.password) if d.password else None
    with db(True) as c:
        u = c.execute("SELECT * FROM users WHERE name=?", (d.name,)).fetchone()
        if (u and (u["admin"] or d.create)) or (not u and not d.create):
            error("Недоступная учётная запись или имя занято.", 409)
        if not set(d.access) <= set(r[0] for r in c.execute("SELECT slug FROM shares")):
            error("Папка не найдена.", 404)
        if not u:
            if not secret:
                error("Задайте пароль.")
            c.execute(
                "INSERT INTO users(name,pass,admin,enabled,created) VALUES(?,?,0,?,?)",
                (d.name, secret, d.enabled, now()),
            )
        else:
            c.execute(
                "UPDATE users SET pass=coalesce(?,pass),enabled=? WHERE name=?",
                (secret, d.enabled, d.name),
            )
            if secret or not d.enabled:
                c.execute("DELETE FROM sessions WHERE name=?", (d.name,))
                c.execute("UPDATE users SET dav=NULL WHERE name=?", (d.name,))
        c.execute("DELETE FROM access WHERE name=?", (d.name,))
        c.executemany(
            "INSERT INTO access VALUES(?,?,?)",
            [(d.name, k, mode) for k, mode in d.access.items()],
        )
        audit(c, user["name"], "Доступ пользователя изменён", detail=d.name)
    return {"ok": True}


@app.get("/api/files/{slug}")
def files(slug: str, path: str = "", q: str = "", user=Depends(member)):
    return v.listing(user, slug, path, q.strip())


@app.put("/api/upload/{slug}")
async def upload(request: Request, slug: str, path: str, user=Depends(member)):
    await v.upload(request, user, slug, path)
    return {"ok": True}


@app.get("/api/download/{slug}")
def download(slug: str, path: str, user=Depends(member)):
    return v.download(user, slug, path)


class Change(Payload):
    path: str
    name: str = ""


@app.post("/api/files/{slug}/{action}")
def change(
    slug: str,
    action: Literal["mkdir", "rename", "remove"],
    d: Change,
    user=Depends(member),
):
    if action == "mkdir":
        v.mkdir(user, slug, d.path)
    if action == "rename":
        v.rename(user, slug, d.path, d.name)
    if action == "remove":
        v.remove(user, slug, d.path)
    return {"ok": True}


@app.post("/api/trash/{key}")
def undo(key: str, user=Depends(admin)):
    v.untrash(user, key)
    return {"ok": True}


@app.post("/api/trash/{key}/purge")
def purge(key: str, d: Change, user=Depends(admin)):
    v.purge(user, key, d.path)
    return {"ok": True}


@app.post("/api/backup/{slug}")
def backup(slug: str, user=Depends(admin)):
    with db(True) as c:
        return {"id": copies.enqueue(c, user["name"], slug)}


@app.post("/api/copies/{key}/{action}")
def check(key: str, action: Literal["verify", "restore"], user=Depends(admin)):
    with db(True) as c:
        src = copies.source(c, key)
        return {"id": copies.enqueue(c, user["name"], src["slug"], action, key)}


@app.get("/api/archive/{key}")
def archive(key: str, user=Depends(admin)):
    with db() as c:
        src = copies.source(c, key)
    p = m.BACK / src["file"]
    v.safe(p)
    return FileResponse(p, filename=p.name, media_type="application/zip")


@app.get("/api/truenas")
def inventory(user=Depends(admin)):
    return remote.request()


class Command(Payload):
    target: str = Field(min_length=1, max_length=255)


@app.post("/api/truenas/{action}")
def command(
    action: Literal["start", "stop", "snapshot"], d: Command, user=Depends(admin)
):
    with db(True) as c:
        audit(c, user["name"], "Запрос TrueNAS", detail=action + " " + d.target)
    return remote.request(action, d.target)
