"""WebDAV subset. Dedicated revocable keys, same authorization as the web UI."""

import base64
from email.utils import formatdate
from xml.etree import ElementTree as ET
from urllib.parse import quote
from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool
import core as m
import vault as v

METHODS = ["OPTIONS", "PROPFIND", "GET", "HEAD", "MKCOL", "PUT", "DELETE"]
ET.register_namespace("D", "DAV:")


def element(parent, tag, text=None):
    el = ET.SubElement(parent, "{DAV:}" + tag)
    if text is not None:
        el.text = str(text)
    return el


def dav_user(request):
    try:
        typ, blob = request.headers.get("authorization", "").split(" ", 1)
        if typ.lower() != "basic":
            return
        name, key = base64.b64decode(blob, validate=True).decode().split(":", 1)
    except (UnicodeError, ValueError):
        return
    with m.db() as c:
        u = c.execute(
            "SELECT name,admin,dav AS _dav FROM users WHERE name=? AND dav=? AND enabled=1",
            (name, m.digest(key)),
        ).fetchone()
    if u:
        return dict(u)


def props(user, slug, path, depth):
    root = ET.Element("{DAV:}multistatus")

    def add(relative, title, isdir=True, size=0, updated=None):
        r = element(root, "response")
        element(
            r, "href", "/dav/" + quote(relative) + ("/" if relative and isdir else "")
        )
        st = element(r, "propstat")
        p = element(st, "prop")
        element(p, "displayname", title)
        kind = element(p, "resourcetype")
        if isdir:
            element(kind, "collection")
        else:
            element(p, "getcontentlength", size)
            element(p, "getcontenttype", "application/octet-stream")
        if updated:
            element(p, "getlastmodified", formatdate(updated, usegmt=True))
        element(st, "status", "HTTP/1.1 200 OK")

    if not slug:
        add("", "Mango NAS")
        if depth:
            for s in m.visible(user):
                add(s["slug"], s["slug"])
    else:
        with v.lock(slug):
            with m.db() as c:
                m.role(c, user, slug)
            p = v.resolve(slug, path)
            s = p.stat()
            rel = v.join(slug, path) if path else slug
            add(rel, p.name, p.is_dir(), s.st_size, s.st_mtime)
            if depth and p.is_dir():
                for e in v.entries(p):
                    add(
                        v.join(rel, e["name"]),
                        e["name"],
                        e["dir"],
                        e["bytes"],
                        e["modified"],
                    )
    return Response(
        ET.tostring(root, encoding="utf-8", xml_declaration=True),
        207,
        media_type="application/xml",
    )


async def serve(request: Request, resource: str = ""):
    method = request.method
    if method == "OPTIONS":
        return Response(
            status_code=200, headers={"DAV": "1", "Allow": ", ".join(METHODS)}
        )
    user = dav_user(request)
    if not user:
        return Response(
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Mango NAS", charset="UTF-8"'},
        )
    slug, _, path = resource.removesuffix("/").partition("/")
    if method == "PROPFIND":
        depth = request.headers.get("depth", "1")
        if depth not in ("0", "1"):
            m.error("Поддерживаются Depth 0 и 1.", 403)
        return await run_in_threadpool(props, user, slug, path, depth == "1")
    if not slug or not path:
        m.error("Выберите объект внутри общей папки.", 403)
    if method in ("GET", "HEAD"):
        return await run_in_threadpool(v.download, user, slug, path, method == "HEAD")
    if method == "PUT":
        await v.upload(request, user, slug, path)
    if method == "MKCOL":
        await run_in_threadpool(v.mkdir, user, slug, path)
    if method == "DELETE":
        await run_in_threadpool(v.remove, user, slug, path)
        return Response(status_code=204)
    return Response(status_code=201)
