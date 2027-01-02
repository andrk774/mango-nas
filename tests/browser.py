"""End-to-end web tests against a disposable process. Never touch installed volumes."""

import os
import sys
import tempfile
from pathlib import Path
import socket
import subprocess
import time
import secrets
import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run(url, pw):
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium")
        )
        p = browser.new_page(viewport={"width": 1400, "height": 950})
        p.set_default_timeout(7000)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(url)

        def act(k, ident=None):
            p.locator(
                f'[data-act="{k}"]'
                + (f'[data-id="{ident}"]' if ident is not None else "")
            ).first.click()

        def submit():
            p.click("#edit [type=submit]")
            p.wait_for_selector("dialog", state="hidden")

        def name(s):
            p.fill("dialog [name=name]", s)

        def login(who):
            p.fill("#login [name=name]", who)
            p.fill("#login [name=password]", pw)
            p.click("#login button")
            p.wait_for_selector(".hero")

        login("admin")
        act("share")
        p.fill("[name=title]", "Общие материалы")
        p.fill("[name=slug]", "shared")
        submit()
        act("nav", "files")
        act("open", "shared")
        act("mkdir")
        name("Задания")
        submit()
        p.get_by_text("Задания", exact=True).first.click()
        p.wait_for_selector(".crumb >> text=Задания")
        act("upload")
        p.set_input_files(
            "input[type=file]",
            {"name": "Копия.txt", "mimeType": "text/plain", "buffer": b"private"},
        )
        submit()
        p.wait_for_selector(".filelink")
        act("rename")
        name("Готово.txt")
        submit()
        p.wait_for_selector('a.filelink:has-text("Готово")')
        with p.expect_download() as dl:
            p.click("a.filelink")
        assert dl.value.path().read_bytes() == b"private"
        act("trash", "0")
        submit()
        act("nav", "trash")
        act("undo")
        submit()
        act("nav", "files")
        act("open", "shared")
        p.fill("[name=q]", "готово")
        p.click("#find button[type=submit]")
        p.wait_for_selector('a.filelink:has-text("Готово")')
        print("PASS create, upload, download, rename, trash, undo, recursive search")
        act("nav", "users")
        act("user", "")
        name("reader")
        p.fill("dialog [name=password]", pw)
        p.select_option("[name=s_shared]", "ro")
        submit()
        p.wait_for_selector('.item:has-text("reader")')
        act("nav", "backups")
        act("quota", "shared")
        p.check("[name=daily]")
        submit()
        p.wait_for_selector("text=Следующая копия")
        act("backup", "shared")
        submit()
        p.wait_for_selector("[data-act=verify]", timeout=15000)
        act("verify")
        p.wait_for_selector("text=SHA-256 совпадает", timeout=15000)
        act("restore")
        submit()
        p.wait_for_selector("text=Восстановлено-", timeout=15000)
        print("PASS users, schedule, backup, verify and restore")
        def unavailable_backup(route):
            data = route.fetch().json()
            data.update(backupVolume=None, sameDevice=None)
            route.fulfill(json=data)

        p.route("**/api/status", unavailable_backup)
        act("nav", "disks")
        p.wait_for_selector('#content [role=alert]:has-text("Том для копий")')
        assert p.locator(".usage").count() == 1
        assert "Файловый том" in p.inner_text("#content")
        assert "на одной файловой системе" not in p.inner_text("#content")
        p.unroute("**/api/status", unavailable_backup)
        act("refresh")
        p.wait_for_selector("#content .usage >> nth=1")
        assert not p.locator("#content [role=alert]").count()
        print("PASS backup volume warning and recovery")
        act("smart")
        p.set_input_files(
            "input[type=file]",
            {
                "name": "test.json",
                "mimeType": "application/json",
                "buffer": b'{"json_format_version":[1,0],"smartctl":true,"temperature":{"current":39},"smart_status":{"passed":true},"nvme_smart_health_information_log":{"media_errors":2}}',
            },
        )
        submit()
        assert "39" in p.inner_text(
            "#smart-report"
        ) and "Нужна проверка" in p.inner_text("#smart-report")
        print("PASS local SMART report and media error warning")
        act("nav", "photos")
        p.select_option("#sync select", "shared")
        shot = {
            "name": "test.png",
            "mimeType": "image/png",
            "buffer": __import__("base64").b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2P4//8/AwAI/AL+KDvDcAAAAABJRU5ErkJggg=="
            ),
        }
        p.set_input_files("#sync input", [shot, shot])
        p.click("#sync [type=submit]")
        p.wait_for_selector("#progress:has-text('Добавлено 1 · Уже в альбоме 1')")
        act("album")
        p.wait_for_selector("a.filelink:has-text('.png')")
        act("nav", "system")
        act("plan")
        p.select_option("#edit select", "raidz2")
        p.click("#edit [type=submit]")
        p.wait_for_selector("dialog .error:has-text('минимум 4')")
        p.fill("#edit [name=count]", "4")
        p.click("#edit [type=submit]")
        p.wait_for_selector("dialog code:has-text('raidz2')")
        assert "8 ТБ" in p.inner_text("dialog")
        act("close")
        act("sharePlan")
        p.click("#edit [type=submit]")
        p.wait_for_selector("dialog code:has-text('share family')")
        act("close")
        act("nav", "store")
        act("appDetails", "tools")
        p.wait_for_selector("dialog code:has-text('sha256')")
        act("close")
        print(
            "PASS phone, deduplication, RAIDZ calculator, share planner and app catalog"
        )
        for page in (
            "photos",
            "store",
            "system",
            "disks",
            "files",
            "backups",
            "trash",
            "users",
            "events",
            "truenas",
            "network",
            "home",
        ):
            p.set_viewport_size(dict(width=1400, height=850))
            act("nav", page)
            p.wait_for_selector('nav .active[data-id="' + page + '"]')
            for width in (320, 360, 390, 680, 720, 768, 960, 985, 1080, 1280, 1440):
                p.set_viewport_size(dict(width=width, height=860))
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                    page,
                    width,
                )
        print("PASS 12 pages, 11 viewport widths")
        act("profile")
        act("logout")
        login("reader")
        assert p.locator(".tile").count() == 1
        assert not p.locator("nav [data-id=store],nav [data-id=system]").count()
        act("open", "shared")
        p.wait_for_selector(".filelink")
        assert (
            p.locator("[data-act=upload],[data-act=mkdir],[data-act=trash]").count()
            == 0
        )
        act("nav", "network")
        act("renew")
        p.click("#edit button[type=submit]")
        token = p.input_value("#edit [name=key]")
        assert len(token) > 20
        with httpx.Client(
            base_url=url, trust_env=False, auth=("reader", token)
        ) as client:
            assert client.request("PROPFIND", "/dav/").status_code == 207
            assert client.put("/dav/shared/no", content=b"no").status_code == 403
            assert client.get("/dav/shared/Задания/Готово.txt").content == b"private"
            act("close")
            act("revoke")
            submit()
            assert client.get("/dav/shared/Задания/Готово.txt").status_code == 401
        assert not errors, errors
        print("PASS reader rights, WebDAV and key revocation, no JS errors")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        env = {
            "NAS_HOME": folder,
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        pw = secrets.token_urlsafe(16)
        subprocess.run(
            [sys.executable, "manage.py", "admin", "--sample", "--stdin"],
            cwd=ROOT,
            env=env,
            input=pw,
            text=True,
            check=True,
        )
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "main:app",
                "--port",
                str(port),
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=env,
        )
        try:
            url = f"http://127.0.0.1:{port}"
            for _ in range(100):
                try:
                    if httpx.get(url + "/health", trust_env=False).is_success:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)
            run(url, pw)
        finally:
            proc.terminate()
            proc.wait(timeout=12)
