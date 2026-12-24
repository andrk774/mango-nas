"""Single instance, sole writer. No user selects a host directory."""

import hashlib
import os
import re
import secrets
import shutil
import stat
import threading
import time
from urllib.parse import quote
from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
import core as m
from core import db, error, audit, role, now

locks = [threading.RLock() for _ in range(128)]
totals = {}


def lock(slug):
    return locks[hash(slug) % len(locks)]


def component(v):
    if (
        not isinstance(v, str)
        or not v
        or v.startswith((".", " "))
        or v.endswith((" ", "."))
        or len(v.encode()) > 230
        or re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', v)
    ):
        error("Недопустимое имя файла или каталога.")
    return v


def parts(path):
    # Leave room for the prefix added by an additive restore. Keep the same
    # component and relative length limits inside each restored snapshot.
    if len(path.encode()) > 3800 or path.count("/") >= 80:
        error("Слишком длинный путь.")
    relative = re.sub(r"^(?:Восстановлено-[0-9]{8}-[0-9]{6}-[0-9a-f]{5}/)+", "", path)
    if len(relative.encode()) > 3000 or relative.count("/") >= 64:
        error("Слишком длинный путь.")
    return [component(n) for n in path.split("/")] if path else []


def join(path, name):
    return f"{path}/{name}" if path else name


def safe(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        error("Объект не найден.", 404)
    if not (stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink == 1)):
        error("Ссылки и специальные файлы не поддерживаются.", 403)
    return s


def resolve(slug, path="", folder=False):
    p = m.DATA / m.validate_id(slug)
    names = parts(path)
    for name in names:
        if not stat.S_ISDIR(safe(p).st_mode):
            error("Каталог не найден.", 404)
        p = p / name
    s = safe(p)
    if (folder or not names) and not stat.S_ISDIR(s.st_mode):
        error("Ожидается каталог.", 409)
    return p


def unused(slug, path):
    names = parts(path)
    if not names:
        error("Укажите имя.")
    dest = resolve(slug, "/".join(names[:-1]), True) / names[-1]
    if os.path.lexists(dest):
        error("Такое имя уже занято. Перезапись отключена.", 409)
    return dest


def entries(folder):
    for p in folder.iterdir():
        component(p.name)
        s = safe(p)
        isdir = stat.S_ISDIR(s.st_mode)
        yield dict(
            name=p.name,
            dir=isdir,
            bytes=0 if isdir else s.st_size,
            modified=int(s.st_mtime),
        )


def walk(folder, prefix=""):
    for e in entries(folder):
        name = join(prefix, e["name"])
        parts(name)
        yield name, e
        if e["dir"]:
            yield from walk(folder / e["name"], name)


def invalidate(slug):
    totals.pop(m.DATA / slug, None)


def summary(slug):
    root = m.DATA / slug
    cached = totals.get(root)
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    with lock(slug):
        result = usage(slug)
        totals[root] = (time.monotonic(), result)
        return result


def usage(slug):
    count = size = 0
    for path, e in walk(resolve(slug)):
        if not e["dir"]:
            size += e["bytes"]
            count += 1
    return dict(files=count, used=size)


def free_for(root, needed):
    if shutil.disk_usage(root).free < needed + m.RESERVE:
        error("Недостаточно места с учётом резерва.", 507)


def quota(s, additional):
    if s["quota"] and usage(s["slug"])["used"] + additional > s["quota"]:
        error("Превышена квота папки.", 507)


def create_share(actor, slug, title, color, icon, limit):
    m.validate_id(slug)
    component(title)
    if color not in m.COLORS or icon not in m.KINDS or limit < 0:
        error("Проверьте параметры папки.")
    with lock(slug), db(True) as c:
        path = m.DATA / slug
        if (
            os.path.lexists(path)
            or c.execute(
                "SELECT 1 FROM shares WHERE slug=? OR title=?", (slug, title)
            ).fetchone()
        ):
            error("Имя или сетевой адрес уже заняты.", 409)
        c.execute(
            "INSERT INTO shares(slug,title,color,icon,quota) VALUES(?,?,?,?,?)",
            (slug, title, color, icon, limit),
        )
        path.mkdir(0o700)
        audit(c, actor, "Создана общая папка", slug, title)


def listing(user, slug, path, query=""):
    with lock(slug):
        with db() as c:
            role(c, user, slug)
        root = resolve(slug, path, True)
        if query:
            rows = []
            for local, e in walk(root):
                if query.casefold() in e["name"].casefold():
                    rows.append({**e, "path": join(path, local)})
                    if len(rows) > 500:
                        break
        else:
            rows = [{**e, "path": join(path, e["name"])} for e in entries(root)]
    return dict(
        items=sorted(
            rows[:500] if query else rows,
            key=lambda e: (not e["dir"], e["name"].casefold()),
        ),
        more=bool(query and len(rows) > 500),
    )


def mkdir(user, slug, path):
    with lock(slug), db(True) as c:
        role(c, user, slug, True)
        unused(slug, path).mkdir(0o700)
        audit(c, user["name"], "Создан каталог", slug, path)


def rename(user, slug, path, name):
    with lock(slug), db(True) as c:
        role(c, user, slug, True)
        if not path:
            error("Выберите объект.")
        src = resolve(slug, path)
        target = join(path.rpartition("/")[0], component(name))
        dest = unused(slug, target)
        if src.is_dir():
            for rel, _ in walk(src):
                parts(join(target, rel))
        src.rename(dest)
        audit(c, user["name"], "Переименование", slug, path + " → " + target)


def remove(user, slug, path):
    if not path:
        error("Корневую папку перемещать нельзя.")
    with lock(slug), db(True) as c:
        role(c, user, slug, True)
        p = resolve(slug, path)
        key = secrets.token_hex(16)
        c.execute(
            "INSERT INTO trash VALUES(?,?,?,?,?)",
            (key, slug, path, now(), user["name"]),
        )
        audit(c, user["name"], "В корзину", slug, path)
        p.rename(m.DATA / ".trash" / key)
        invalidate(slug)


def untrash(user, key):
    with db() as c:
        row = c.execute("SELECT * FROM trash WHERE id=?", (key,)).fetchone()
    if not row:
        error("В корзине нет такого объекта.", 404)
    slug = row["slug"]
    with lock(slug), db(True) as c:
        s = role(c, user, slug, True)
        p = m.DATA / ".trash" / row["id"]
        st = safe(p)
        size = sum(e["bytes"] for _, e in walk(p)) if p.is_dir() else st.st_size
        quota(s, size)
        dest = unused(slug, row["path"])
        c.execute("DELETE FROM trash WHERE id=?", (key,))
        audit(c, user["name"], "Возврат из корзины", slug, row["path"])
        p.rename(dest)
        invalidate(slug)


def download(user, slug, path, head=False):
    with lock(slug):
        with db() as c:
            role(c, user, slug)
        p = resolve(slug, path)
        if not p.is_file():
            error("Выберите файл.", 409)
        f = os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "rb")
        size = os.fstat(f.fileno()).st_size

    def chunks():
        with f:
            while data := f.read(512 * 1024):
                yield data

    if head:
        f.close()
    return StreamingResponse(
        chunks() if not head else iter(()),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(p.name, safe=""),
            "Content-Length": str(size),
        },
    )


def commit(user, slug, path, tmp, size):
    with lock(slug), db(True) as c:
        share = role(c, user, slug, True)
        dest = unused(slug, path)
        quota(share, size)
        free_for(m.DATA, 0)
        tmp.rename(dest)
        invalidate(slug)
        audit(c, user["name"], "Загрузка", slug, path)


def photo_type(head):
    for magic, ext in [
        (b"\xff\xd8\xff", "jpg"),
        (b"\x89PNG\r\n\x1a\n", "png"),
        (b"GIF87a", "gif"),
        (b"GIF89a", "gif"),
    ]:
        if head.startswith(magic):
            return ext
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"mif1"):
            return "heic"
        if brand in (b"avif", b"avis"):
            return "avif"
    error("Нужен снимок JPEG, PNG, GIF, HEIC, AVIF или WebP.", 415)


def save_photo(user, slug, head, tmp, size, digest):
    ext = photo_type(head)
    folder = "Фото с телефона"
    path = join(folder, digest + "." + ext)
    with lock(slug), db(True) as c:
        share = role(c, user, slug, True)
        album = resolve(slug) / folder
        if os.path.lexists(album):
            resolve(slug, folder, True)
            if os.path.lexists(album / (digest + "." + ext)):
                dest = resolve(slug, path)
                if dest.is_file() and dest.stat().st_size == size:
                    with dest.open("rb") as f:
                        if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                            return {"path": path, "duplicate": True}
                error("Объект с таким именем отличается. Перезапись отключена.", 409)
        quota(share, size)
        free_for(m.DATA, 0)
        album.mkdir(0o700, exist_ok=True)
        tmp.rename(unused(slug, path))
        invalidate(slug)
        audit(c, user["name"], "Фото с телефона", slug, path)
        return {"path": path, "duplicate": False}


async def upload(request: Request, user, slug, path, photo=False):
    with db() as c:
        role(c, user, slug, True)
    parts(path)
    expected = request.headers.get("content-length")
    if not expected or not expected.isdigit():
        error("Нужен Content-Length.", 411)
    expected = int(expected)
    if expected > m.LIMIT:
        error("Размер файла превышает лимит.", 413)

    def preflight():
        with lock(slug), db() as c:
            share = role(c, user, slug, True)
            if not photo:
                unused(slug, path)
                quota(share, expected)
            free_for(m.DATA, expected)

    await run_in_threadpool(preflight)
    tmp = m.DATA / ".incoming" / secrets.token_hex(16)
    size = 0
    head = b""
    digest = hashlib.sha256()
    try:
        with tmp.open("xb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > expected:
                    error("Размер загрузки изменился.")
                if chunk:
                    if photo:
                        head += chunk[: 32 - len(head)]
                        digest.update(chunk)
                    free_for(m.DATA, len(chunk))
                    await run_in_threadpool(f.write, chunk)
            if size != expected:
                error("Загрузка не завершилась.")
            await run_in_threadpool(f.flush)
            await run_in_threadpool(os.fsync, f.fileno())
        if photo:
            return await run_in_threadpool(
                save_photo, user, slug, head, tmp, size, digest.hexdigest()
            )
        await run_in_threadpool(commit, user, slug, path, tmp, size)
    finally:
        tmp.unlink(missing_ok=True)


def purge(user, key, confirm):
    with db(True) as c:
        row = c.execute("SELECT * FROM trash WHERE id=?", (key,)).fetchone()
        if not row:
            error("Объект не найден.", 404)
        if row["path"] != confirm or not re.fullmatch(r"[0-9a-f]{32}", key):
            error("Подтверждение не совпадает.", 409)
        path = m.DATA / ".trash" / key
        safe(path)
        audit(c, user["name"], "Удаление из корзины", row["slug"], row["path"])
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        c.execute("DELETE FROM trash WHERE id=?", (key,))
