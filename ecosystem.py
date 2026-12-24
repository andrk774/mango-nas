"""Mango ID (Keycloak), explicitly linked, non-privileged accounts."""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import urllib.request
from urllib.parse import urlencode, urlsplit
import jwt
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
import core as m

router = APIRouter()
CALLBACK = "/auth/callback"
COOKIE = "__Host-mango_flow"


def settings():
    issuer, origin, client, secret = (
        os.getenv("MANGO_" + s, "")
        for s in ("ISSUER", "ORIGIN", "CLIENT_ID", "CLIENT_SECRET")
    )
    if not (m.SECURE and client and secret and issuer and origin):
        return None
    try:
        for value in (issuer, origin):
            u = urlsplit(value)
            if (
                u.scheme != "https"
                or not u.hostname
                or u.username is not None
                or u.query
                or u.fragment
                or value.endswith("/")
                or (value == origin and u.path)
            ):
                return None
    except ValueError:
        return None
    return issuer, origin + CALLBACK, client, secret


class Link(BaseModel):
    name: str
    subject: str = Field(max_length=255)


@router.post("/api/link")
def link(d: Link, request: Request):
    user = m.current(request)
    if not user["admin"]:
        m.error("Нужны права администратора.", 403)
    sub = d.subject.strip()
    cfg = settings()
    with m.db(True) as c:
        if not c.execute(
            "SELECT 1 FROM users WHERE name=? AND admin=0", (d.name,)
        ).fetchone():
            m.error("Нужен обычный пользователь.")
        c.execute("DELETE FROM links WHERE name=?", (d.name,))
        if sub:
            if not cfg:
                m.error("Сначала настройте Mango ID.", 409)
            try:
                c.execute("INSERT INTO links VALUES(?,?,?)", (d.name, cfg[0], sub))
            except sqlite3.IntegrityError:
                m.error("Эта учётная запись уже связана.", 409)
        c.execute("DELETE FROM sessions WHERE name=?", (d.name,))
        m.audit(c, user["name"], "Изменена привязка Mango ID", detail=d.name)
    return {"ok": True}


@router.get("/api/identity")
def enabled():
    return {"enabled": bool(settings())}


@router.get("/auth/start")
def start(request: Request):
    cfg = settings()
    if not cfg:
        m.error("Mango ID не настроен.", 503)
    issuer, redirect, client, _ = cfg
    state, browser, nonce, verifier = [m.token() for _ in range(4)]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    with m.db(True) as c:
        c.execute("DELETE FROM oidc WHERE expires<=?", (m.now(),))
        if c.execute("SELECT count(*) FROM oidc").fetchone()[0] >= 256:
            m.error("Повторите позже.", 429)
        c.execute(
            "INSERT INTO oidc VALUES(?,?,?,?,?)",
            (m.digest(state), m.digest(browser), nonce, verifier, m.now() + 300),
        )
    url = (
        issuer
        + "/protocol/openid-connect/auth?"
        + urlencode(
            dict(
                client_id=client,
                redirect_uri=redirect,
                response_type="code",
                scope="openid",
                state=state,
                nonce=nonce,
                code_challenge=challenge,
                code_challenge_method="S256",
            )
        )
    )
    r = RedirectResponse(url, 303)
    r.set_cookie(
        COOKIE, browser, httponly=True, secure=True, samesite="lax", max_age=300
    )
    return r


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, data=None):
    with urllib.request.build_opener(NoRedirect()).open(
        url, data=urlencode(data).encode() if data else None, timeout=8
    ) as response:
        return json.loads(response.read(262144))


def verify(cfg, flow, code):
    issuer, redirect, client, secret = cfg
    url = issuer + "/protocol/openid-connect/"
    token = fetch(
        url + "token",
        dict(
            grant_type="authorization_code",
            code=code,
            client_id=client,
            client_secret=secret,
            redirect_uri=redirect,
            code_verifier=flow["verifier"],
        ),
    )["id_token"]
    kid = jwt.get_unverified_header(token)["kid"]
    keys = jwt.PyJWKSet.from_dict(fetch(url + "certs"))
    claims = jwt.decode(
        token,
        keys[kid].key,
        algorithms=["RS256"],
        audience=client,
        issuer=issuer,
        options={"require": ["sub", "iss", "iat", "exp", "aud", "nonce"]},
    )
    if (
        claims["nonce"] != flow["nonce"]
        or claims.get("azp", client) != client
        or (
            isinstance(claims["aud"], list)
            and len(claims["aud"]) > 1
            and "azp" not in claims
        )
    ):
        raise ValueError()
    return claims["sub"]


@router.get(CALLBACK)
def callback(request: Request, state: str = "", code: str = ""):
    cfg = settings()
    if not cfg or not code or len(code) > 4096:
        m.error("Вход через Mango ID отменён.", 403)
    with m.db(True) as c:
        flow = c.execute(
            "DELETE FROM oidc WHERE state=? AND browser=? AND expires>? RETURNING *",
            (m.digest(state), m.digest(request.cookies.get(COOKIE, "")), m.now()),
        ).fetchone()
    if not flow:
        m.error("Запрос устарел. Повторите вход.", 403)
    try:
        sub = verify(cfg, flow, code)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        StopIteration,
        OSError,
        jwt.PyJWTError,
    ):
        m.error("Не удалось подтвердить Mango ID.", 403)
    raw = secrets.token_urlsafe(32)
    with m.db(True) as c:
        row = c.execute(
            "SELECT name FROM links JOIN users USING(name) WHERE issuer=? AND subject=? AND enabled AND NOT admin",
            (cfg[0], sub),
        ).fetchone()
        if not row:
            m.error("Нет активной привязки Mango ID.", 403)
        c.execute("DELETE FROM sessions WHERE expires<=?", (m.now(),))
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (m.digest(raw), row[0], m.now() + 43200),
        )
        m.audit(c, row[0], "Вход через Mango ID")
    r = RedirectResponse("/", 303)
    r.delete_cookie(COOKIE, secure=True)
    r.set_cookie(
        m.COOKIE, raw, httponly=True, secure=True, samesite="lax", max_age=43200
    )
    return r
