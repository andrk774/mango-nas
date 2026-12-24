"""Admin store queue and one-way photo import."""

import hmac
import os
import json
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
import core as m
import ecosystem
from catalog import APPS, TRANSITIONS
import vault as v

router = APIRouter()


def expire(c):
    c.execute(
        "UPDATE commands SET state='expired' WHERE state='queued' AND ts<?",
        (m.now() - 180,),
    )
    c.execute(
        "UPDATE commands SET state='unknown' WHERE state='running' AND ts<?",
        (m.now() - 900,),
    )


def connected(c):
    row = c.execute("SELECT * FROM agent").fetchone()
    return (
        row
        and row["seen"] > m.now() - 120
        and len(os.getenv("NAS_AGENT_TOKEN", "")) >= 40
    )


def status(c):
    row = c.execute("SELECT * FROM agent").fetchone()
    return dict(
        online=bool(connected(c)),
        seen=row["seen"] if row else 0,
        report=json.loads(row["report"]) if row else {},
        catalog=APPS,
        commands=[
            dict(r, state=r["display"])
            for r in c.execute(
                """SELECT *, CASE WHEN state='queued' AND ts<? THEN 'expired'
                WHEN state='running' AND ts<? THEN 'unknown' ELSE state END display
                FROM commands ORDER BY rowid DESC LIMIT 12""",
                (m.now() - 180, m.now() - 900),
            )
        ],
        identity=bool(ecosystem.settings()),
        linked=[
            r[0]
            for r in c.execute(
                "SELECT name FROM links WHERE issuer=?", (os.getenv("MANGO_ISSUER"),)
            )
        ],
    )


class Command(BaseModel):
    app: str
    action: Literal["install", "start", "stop"]


@router.post("/api/store")
def store(d: Command, request: Request):
    user = m.current(request)
    if not user["admin"]:
        m.error("Нужны права администратора.", 403)
    if d.app not in APPS:
        m.error("Нет в каталоге.")
    with m.db(True) as c:
        if not connected(c):
            m.error("Агент сервера не подключён.", 503)
        expire(c)
        if c.execute(
            "SELECT 1 FROM commands WHERE app=? AND state IN ('queued','running')",
            (d.app,),
        ).fetchone():
            m.error("Уже есть задание.", 409)
        report = json.loads(c.execute("SELECT report FROM agent").fetchone()[0])
        if TRANSITIONS.get(report["apps"].get(d.app)) != d.action:
            m.error("Обновите состояние контейнера.", 409)
        c.execute(
            "INSERT INTO commands VALUES(?,?,?,?,?,'queued')",
            (m.token(), d.app, d.action, user["name"], m.now()),
        )
        m.audit(c, user["name"], "Магазин приложений", detail=f"{d.app} · {d.action}")
    return {"ok": True}


class Report(BaseModel):
    apps: dict[str, Literal["missing", "running", "stopped", "conflict", "error"]]
    disks: list[dict] = Field(default_factory=list, max_length=32)
    shares: list[str] = Field(default_factory=list, max_length=100)
    done: str = ""
    ok: bool = False


@router.post("/api/agent")
def heartbeat(d: Report, request: Request):
    token = os.getenv("NAS_AGENT_TOKEN", "")
    if len(token) < 40 or not hmac.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
    ):
        m.error("Доступ запрещён.", 403)
    with m.db(True) as c:
        expire(c)
        c.execute(
            "INSERT OR REPLACE INTO agent VALUES(1,?,?)",
            (m.now(), d.model_dump_json(exclude={"done", "ok"})),
        )
        if d.done:
            state = "done" if d.ok else "failed"
            row = c.execute(
                "UPDATE commands SET state=? WHERE id=? AND state='running' RETURNING *",
                (state, d.done),
            ).fetchone()
            if row:
                m.audit(c, row["actor"], "Магазин · " + state, detail=row["app"])
            return {}
        row = c.execute(
            "UPDATE commands SET state='running',ts=? WHERE id=(SELECT id FROM commands WHERE state='queued' ORDER BY rowid LIMIT 1) RETURNING id,app,action",
            (m.now(),),
        ).fetchone()
        c.execute(
            "DELETE FROM commands WHERE rowid<(SELECT max(rowid)-500 FROM commands) AND state NOT IN ('queued','running')"
        )
        return dict(row) if row else {}


@router.put("/api/photos/{slug}")
async def photos(slug: str, request: Request):
    return await v.upload(request, m.current(request), slug, "", photo=True)
