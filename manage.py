"""Interactive first administrator creation and optional sample folders."""

import argparse
import getpass
import os
import sys
from fastapi import HTTPException
import core as m
import vault


def init():
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument(
        "--sample",
        action="store_true",
        help="Примеры папок только для пустого каталога",
    )
    p.add_argument("--stdin", action="store_true", help="Прочитать пароль из stdin")
    p.add_argument(
        "--reset",
        action="store_true",
        help="Сменить пароль существующего администратора",
    )
    args = p.parse_args()
    m.setup()
    with m.db() as c:
        found = c.execute("SELECT 1 FROM users WHERE name=?", (args.name,)).fetchone()
        if found and not args.reset:
            p.error(
                "Имя занято. Для смены пароля сотрудника с ролью администратора используйте --reset"
            )
        if args.sample and (
            c.execute("SELECT 1 FROM shares").fetchone()
            or any(not f.name.startswith(".") for f in m.DATA.iterdir())
        ):
            p.error("Нужен пустой каталог данных.")
    if args.stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Пароль администратора (от 12 символов) ")
        if getpass.getpass("Ещё раз ") != password:
            p.error("Разные пароли.")
    m.add_admin(args.name, password)
    if args.sample:
        for slug, title, color, icon in [
            ("docs", "Документы", "blue", "FileText"),
            ("photos", "Фотографии", "orange", "Images"),
            ("media", "Медиатека", "violet", "Film"),
            ("projects", "Проекты", "teal", "CodeXml"),
        ]:
            vault.create_share(args.name, slug, title, color, icon, 0)
        (m.DATA / "docs" / "Добро пожаловать.txt").write_text(
            "Mango NAS\n\nОткройте раздел «Пользователи», добавьте пользователя и назначьте права на нужные папки. В разделе «Подключение» каждый пользователь может выпустить свой ключ WebDAV.\n\nКопии хранятся отдельно. Для защиты от отказа диска выберите другой физический носитель и проверяйте восстановление.\n"
        )
        (m.DATA / "projects" / "План.md").write_text(
            "# Мой сервер\n\n- [ ] Перенести нужные файлы\n- [ ] Настроить доступ\n- [ ] Проверить восстановление копии\n"
        )
    print("Готово. Войдите в Mango NAS.")


if __name__ == "__main__":
    try:
        init()
    except HTTPException as e:
        sys.exit(e.detail)
