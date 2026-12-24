"""Local accounts, audit metadata and private storage roots."""

import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from fastapi import HTTPException

BASE = Path(__file__).resolve().parent
ROOT = Path(os.getenv("NAS_HOME", BASE / "var")).absolute()
STATE = Path(os.getenv("NAS_STATE", ROOT / "state")).absolute()
DATA = Path(os.getenv("NAS_FILES", ROOT / "files")).absolute()
BACK = Path(os.getenv("NAS_BACKUPS", ROOT / "backups")).absolute()
COOKIE = "mango_nas_sid"
SECURE = os.getenv("NAS_HTTPS", "0") == "1"
LIMIT = int(os.getenv("NAS_MAX_MIB", "2048")) * 1024**2
RESERVE = int(os.getenv("NAS_RESERVE_MIB", "256")) * 1024**2
TITLE = os.getenv("NAS_NAME", "Mango Home")[:48]
START = time.monotonic()
COLORS = ("teal", "orange", "blue", "violet", "rose")
KINDS = ("Folder", "Images", "FileText", "Film", "CodeXml", "Music", "Archive")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 name TEXT PRIMARY KEY, pass TEXT NOT NULL, admin INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, dav TEXT UNIQUE, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
 hash TEXT PRIMARY KEY, name TEXT REFERENCES users, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shares(
 slug TEXT PRIMARY KEY,title TEXT NOT NULL UNIQUE,color TEXT, icon TEXT, quota INTEGER NOT NULL, daily INTEGER NOT NULL DEFAULT 0, next INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS access(
 name TEXT REFERENCES users, slug TEXT REFERENCES shares, mode TEXT CHECK(mode IN ('ro','rw')), PRIMARY KEY(name,slug));
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY,time INTEGER NOT NULL,name TEXT NOT NULL,action TEXT NOT NULL,slug TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS trash(
 id TEXT PRIMARY KEY,slug TEXT REFERENCES shares,path TEXT NOT NULL,at INTEGER NOT NULL,actor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY,slug TEXT REFERENCES shares,kind TEXT NOT NULL,actor TEXT NOT NULL,state TEXT NOT NULL,created INTEGER,done INTEGER,
 file TEXT,digest TEXT,size INTEGER,detail TEXT DEFAULT '',source TEXT,automatic INTEGER DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS single_job ON jobs(slug) WHERE state IN ('queued','running');
CREATE TABLE IF NOT EXISTS attempts(k TEXT PRIMARY KEY,expires INTEGER,n INTEGER);
CREATE TABLE IF NOT EXISTS links(name TEXT PRIMARY KEY REFERENCES users, issuer TEXT, subject TEXT, UNIQUE(issuer,subject));
CREATE TABLE IF NOT EXISTS oidc(state TEXT PRIMARY KEY, browser TEXT, nonce TEXT, verifier TEXT, expires INTEGER);
CREATE TABLE IF NOT EXISTS agent(id INTEGER PRIMARY KEY CHECK(id=1),seen INTEGER, report TEXT);
CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY,app TEXT,action TEXT,actor TEXT,ts INTEGER,state TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_command ON commands(app) WHERE state IN ('queued','running');
PRAGMA user_version=2;
"""


def now():
    return int(time.time())


def error(detail, status=400):
    raise HTTPException(status, detail)


def token():
    return secrets.token_urlsafe(32)


def digest(x):
    return hashlib.sha256(x.encode()).hexdigest()


def secret(password, salt=None):
    if not 12 <= len(password) <= 128:
        error("Пароль должен содержать от 12 до 128 символов.")
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=2**15,
        r=8,
        p=2,
        maxmem=64 * 1024**2,
    )
    return salt + ":" + key.hex()


@contextmanager
def db(write=False):
    c = sqlite3.connect(STATE / "mango.db", timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.commit()
    finally:
        c.close()


def setup():
    if LIMIT < 1 or RESERVE < 0 or os.getenv("NAS_HTTPS", "0") not in ("0", "1"):
        raise RuntimeError("Проверьте лимиты и NAS_HTTPS")
    roots = [STATE, DATA, BACK]
    for path in roots:
        if path.resolve() != path or any(
            other == path or other in path.parents
            for other in roots
            if other is not path
        ):
            raise RuntimeError("Нужны три раздельных каталога без символьных ссылок")
        path.mkdir(0o700, parents=True, exist_ok=True)
    for sub in [".trash", ".incoming"]:
        p = DATA / sub
        if p.is_symlink():
            raise RuntimeError("Небезопасный каталог")
        p.mkdir(0o700, exist_ok=True)
    with db() as c:
        c.commit()
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        c.execute("DELETE FROM sessions WHERE expires<=?", (now(),))


def audit(c, name, action, slug=None, detail=""):
    c.execute(
        "INSERT INTO events(time,name,action,slug,detail) VALUES(?,?,?,?,?)",
        (now(), name, action, slug, detail),
    )
    c.execute("DELETE FROM events WHERE id <= (SELECT max(id)-5000 FROM events)")


def validate_id(name):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", name):
        error(
            "Используйте от 2 до 32 строчных латинских букв, цифр, _ или -. Начните с буквы."
        )
    return name


def add_admin(name, password):
    validate_id(name)
    key = secret(password)
    with db(True) as c:
        if c.execute(
            "SELECT 1 FROM users WHERE name=? AND admin=0", (name,)
        ).fetchone():
            error("Имя уже занято.")
        c.execute(
            "INSERT INTO users(name,pass,admin,created) VALUES(?,?,1,?) ON CONFLICT(name) DO UPDATE SET pass=excluded.pass,dav=NULL",
            (name, key, now()),
        )
        c.execute("DELETE FROM sessions WHERE name=?", (name,))
        audit(c, name, "Администратор настроен")


def throttle(ip):
    with db(True) as c:
        c.execute("DELETE FROM attempts WHERE expires<=?", (now(),))
        k = digest(ip)
        r = c.execute("SELECT n FROM attempts WHERE k=?", (k,)).fetchone()
        if r and r[0] >= 15:
            error("Слишком много попыток. Подождите до 5 минут.", 429)
        c.execute(
            "INSERT INTO attempts VALUES(?,?,1) ON CONFLICT(k) DO UPDATE SET n=n+1",
            (k, now() + 300),
        )


def login(name, password, ip):
    throttle(ip)
    with db() as c:
        row = c.execute(
            "SELECT * FROM users WHERE name=? AND enabled=1", (name,)
        ).fetchone()
    expected = row["pass"] if row else "0" * 32 + ":" + "0" * 128
    if (
        not 12 <= len(password) <= 128
        or not hmac.compare_digest(secret(password, expected[:32]), expected)
        or not row
    ):
        error("Проверьте логин и пароль.", 401)
    raw = token()
    with db(True) as c:
        if not c.execute(
            "SELECT 1 FROM users WHERE name=? AND enabled=1 AND pass=?",
            (name, expected),
        ).fetchone():
            error("Войдите заново.", 401)
        c.execute("DELETE FROM attempts WHERE k=?", (digest(ip),))
        c.execute("DELETE FROM sessions WHERE expires<=?", (now(),))
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?)", (digest(raw), name, now() + 43200)
        )
        audit(c, name, "Вход в панель")
    return raw


def current(request):
    with db() as c:
        row = c.execute(
            "SELECT u.name,u.admin,u.dav IS NOT NULL AS has_dav,s.hash AS _session FROM users u JOIN sessions s ON u.name=s.name WHERE s.hash=? AND u.enabled=1 AND s.expires>?",
            (digest(request.cookies.get(COOKIE, "")), now()),
        ).fetchone()
    if not row:
        error("Войдите в Mango NAS.", 401)
    return dict(row)


def revalidate(c, user):
    """Check the credential again inside the same transaction as the operation."""
    if (
        "_session" in user
        and not c.execute(
            "SELECT 1 FROM sessions WHERE hash=? AND name=? AND expires>?",
            (user["_session"], user["name"], now()),
        ).fetchone()
    ):
        error("Войдите заново.", 401)
    if (
        "_dav" in user
        and not c.execute(
            "SELECT 1 FROM users WHERE name=? AND dav=? AND enabled=1",
            (user["name"], user["_dav"]),
        ).fetchone()
    ):
        error("Ключ WebDAV отозван.", 401)


def role(c, user, slug, write=False):
    revalidate(c, user)
    row = c.execute(
        """SELECT s.*,CASE WHEN u.admin THEN 'rw' ELSE a.mode END AS mode
     FROM shares s JOIN users u ON u.name=? AND u.enabled
     LEFT JOIN access a ON a.slug=s.slug AND a.name=u.name WHERE s.slug=?""",
        (user["name"], slug),
    ).fetchone()
    if not row or not row["mode"] or (write and row["mode"] != "rw"):
        error("Нет доступа к папке.", 403)
    return dict(row)


def visible(user):
    with db() as c:
        return [
            role(c, user, r[0])
            for r in c.execute(
                "SELECT slug FROM shares WHERE ? OR slug IN (SELECT slug FROM access WHERE name=?) ORDER BY rowid",
                (user["admin"], user["name"]),
            )
        ]
