"""Local-only Linux operations. Never imported by the web panel."""

import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

CONFIG = Path("/etc/mango-nas")
SHARES = Path("/srv/mango-network")
LAYOUTS = {"raid1": 2, "raid5": 3, "raid6": 4, "mirror": 2, "raidz1": 3, "raidz2": 4}


def call(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=45).strip()


def confirm(operation):
    if (
        not sys.stdin.isatty()
        or input(f"Введите {operation} для подтверждения: ") != operation
    ):
        raise ValueError("Операция не подтверждена")


def device(path):
    if not re.fullmatch(r"/dev/disk/by-id/[A-Za-z0-9_.:+-]{3,180}", path) or re.search(
        r"-part\d+$", path
    ):
        raise ValueError("Укажите постоянный by-id целого диска")
    target = Path(path).resolve(strict=True)
    if not target.is_block_device():
        raise ValueError("Нужен блочный диск")
    data = json.loads(
        call(
            "lsblk",
            "--json",
            "--bytes",
            "-o",
            "NAME,TYPE,SIZE,SERIAL,RO,RM,FSTYPE,MOUNTPOINTS,PTTYPE",
            path,
        )
    )["blockdevices"]
    if len(data) != 1 or data[0]["type"] != "disk" or not data[0]["serial"]:
        raise ValueError("Неизвестный диск")
    return data[0]


def check_empty(d):
    if (
        d.get("children")
        or any(d["mountpoints"])
        or d["fstype"]
        or d["pttype"]
        or d["ro"]
        or d["rm"]
        or d["size"] < 1024**3
    ):
        raise ValueError(
            "Нужны пустые несъёмные диски без разделов, подписей и подключений"
        )


def pool_plan(layout, name, paths):
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,20}", name) or re.match(
        r"(mirror|raidz|spare|log|cache|c[0-9])", name
    ):
        raise ValueError("Проверьте имя массива")
    if (
        layout not in LAYOUTS
        or not LAYOUTS[layout] <= len(paths) <= 16
        or len(set(paths)) != len(paths)
    ):
        raise ValueError("Проверьте уровень и количество разных дисков")
    for path in paths:
        if not re.fullmatch(
            r"/dev/disk/by-id/[A-Za-z0-9_.:+-]{3,180}", path
        ) or re.search(r"-part\d+$", path):
            raise ValueError("Проверьте by-id")
    if layout.startswith("raid") and layout[4].isdigit():
        md = "/dev/md/" + name
        if os.path.lexists(md):
            raise ValueError("Массив уже существует")
        return [
            [
                "mdadm",
                "--create",
                md,
                "--metadata=1.2",
                "--level=" + layout[-1],
                f"--raid-devices={len(paths)}",
                *paths,
            ],
            ["udevadm", "settle"],
            ["mkfs.ext4", "-L", name[:16], md],
        ]
    mount = "/srv/mango-pools/" + name
    if os.path.lexists(mount):
        raise ValueError("Путь уже занят")
    return [
        [
            "zpool",
            "create",
            "-o",
            "ashift=12",
            "-O",
            "compression=lz4",
            "-O",
            "mountpoint=" + mount,
            name,
            layout,
            *paths,
        ]
    ]


def inspect_disks(paths):
    rows = []
    for path in paths:
        d = device(path)
        check_empty(d)
        if call("wipefs", "--no-act", "--noheadings", "--output", "TYPE", path):
            raise ValueError("Обнаружены данные")
        rows.append((d["name"], d["serial"], d["size"]))
    if (
        len({r[0] for r in rows}) != len(rows)
        or len({r[1] for r in rows}) != len(rows)
        or len({r[2] for r in rows}) != 1
    ):
        raise ValueError(
            "Нужны разные диски одинакового размера с уникальными серийными номерами"
        )
    return rows


def pool(args):
    commands = pool_plan(args.layout, args.name, args.devices)
    for cmd in commands:
        print(shlex.join(cmd))
    if not args.apply:
        return
    if not all(shutil.which(c[0]) for c in commands):
        raise ValueError("Установите необходимые утилиты")
    disks = inspect_disks(args.devices)
    print("Данные на этих дисках будут потеряны", disks)
    confirm("CREATE " + args.name + " " + " ".join(r[1] for r in disks))
    if (
        inspect_disks(args.devices) != disks
        or pool_plan(args.layout, args.name, args.devices) != commands
    ):
        raise ValueError("Состав изменился")
    for cmd in commands:
        if cmd[0] == "mkfs.ext4":
            name = Path(cmd[-1]).resolve(strict=True).name
            sysfs = Path("/sys/class/block") / name
            if (
                not re.fullmatch(r"md[0-9]+", name)
                or (sysfs / "md/level").read_text().strip() != args.layout
                or {p.name for p in (sysfs / "slaves").iterdir()}
                != {row[0] for row in disks}
            ):
                raise ValueError(
                    "Устройство md не соответствует плану. Форматирование отменено."
                )
        subprocess.run(cmd, check=True)


def share_plan(name, cidr, uid, gid):
    if not re.fullmatch("[a-z][a-z0-9_]{1,19}", name):
        raise ValueError("Имя папки из 2–20 латинских букв, цифр или _")
    net = ipaddress.IPv4Network(cidr)
    if (
        not any(
            net.subnet_of(ipaddress.IPv4Network(c))
            for c in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
        )
        or net.prefixlen < 24
    ):
        raise ValueError("Укажите частную сеть /24 или уже")
    account = "nas_" + name
    root = SHARES / name
    smb = f"""
[mango_{name}]
    path = {root}/data
    read only = no
    guest ok = no
    valid users = {account}
    hosts allow = {net}
    hosts deny = ALL
    follow symlinks = no
    create mask = 0600
    directory mask = 0700
"""
    nfs = f"{root}/data {net}(rw,sync,all_squash,anonuid={int(uid)},anongid={int(gid)},subtree_check)\n"
    ssh = f"""
Match User {account}
    ChrootDirectory {root}
    ForceCommand internal-sftp -d /data -u 0077
    PasswordAuthentication yes
    DisableForwarding yes
    PermitTTY no
    PermitUserRC no
Match User {account} Address *,!{net}
    DenyUsers {account}
"""
    return smb, nfs, ssh


def replace(file, text, mode=0o600):
    with tempfile.NamedTemporaryFile("w", dir=file.parent, delete=False) as f:
        f.write(text)
        f.flush()
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())
    os.replace(f.name, file)


def share(args):
    name = args.name
    print(*share_plan(name, args.lan, 65534, 65534), sep="\n")
    if not args.apply:
        return
    login = "nas_" + name
    root = SHARES / name
    smb = Path("/etc/samba/smb.conf")
    ssh = Path("/etc/ssh/sshd_config")
    nfs = Path("/etc/exports.d/mango_" + name + ".exports")
    if not all(
        shutil.which(cmd)
        for cmd in (
            "testparm",
            "smbpasswd",
            "useradd",
            "passwd",
            "sshd",
            "exportfs",
            "systemctl",
        )
    ):
        raise ValueError("Проверьте пакеты")
    if (
        any(os.path.lexists(f) for f in (root, nfs))
        or SHARES.is_symlink()
        or smb.is_symlink()
        or ssh.is_symlink()
    ):
        raise ValueError("Путь уже занят или небезопасен")
    if (
        subprocess.run(
            ["getent", "passwd", login], stdout=subprocess.DEVNULL
        ).returncode
        != 2
    ):
        raise ValueError("Учётная запись уже существует")
    old_smb, old_ssh = smb.read_text(), ssh.read_text()
    if "[mango_" + name + "]" in old_smb.lower() or login in old_ssh:
        raise ValueError("Конфигурация уже содержит это имя")
    confirm("SHARE " + name + " " + args.lan)
    SHARES.mkdir(mode=0o755, exist_ok=True)
    root.mkdir(mode=0o755)
    data = root / "data"
    data.mkdir(mode=0o700)
    subprocess.run(
        ["useradd", "-M", "-U", "-d", "/data", "-s", "/usr/sbin/nologin", login],
        check=True,
    )
    user = pwd.getpwnam(login)
    os.chown(data, user.pw_uid, user.pw_gid)
    a, b, c = share_plan(name, args.lan, user.pw_uid, user.pw_gid)
    CONFIG.mkdir(0o700, exist_ok=True)
    nfs.parent.mkdir(0o755, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CONFIG) as tmp:
        src = Path(tmp)
        (src / "smb").write_text(old_smb + a)
        (src / "ssh").write_text(old_ssh + c)
        call("testparm", "-s", str(src / "smb"))
        call("sshd", "-t", "-f", str(src / "ssh"))
        effective = call(
            "sshd",
            "-T",
            "-f",
            str(src / "ssh"),
            "-C",
            f"user={login},host=nas,addr={ipaddress.IPv4Network(args.lan).network_address}",
        )
        for expected in (
            "forcecommand internal-sftp -d /data -u 0077",
            "chrootdirectory " + str(root),
            "disableforwarding yes",
            "passwordauthentication yes",
        ):
            if expected not in effective.splitlines():
                raise ValueError("Конфликт с настройками SSH")
    replace(CONFIG / (name + ".smb.before"), old_smb)
    replace(CONFIG / (name + ".ssh.before"), old_ssh)
    try:
        replace(ssh, old_ssh + c, 0o644)
        replace(smb, old_smb + a, 0o644)
        replace(nfs, b, 0o644)
        subprocess.run(
            ["systemctl", "enable", "--now", "ssh", "smbd", "nfs-server"],
            check=True,
        )
        call("systemctl", "reload", "ssh", "smbd")
        call("exportfs", "-ra")
    except Exception:
        replace(ssh, old_ssh, 0o644)
        replace(smb, old_smb, 0o644)
        nfs.unlink(missing_ok=True)
        subprocess.run(["systemctl", "reload", "ssh", "smbd"])
        subprocess.run(["exportfs", "-ra"])
        raise
    print("Установите пароль SFTP и пароль SMB")
    subprocess.run(["passwd", login], check=True)
    subprocess.run(["smbpasswd", "-a", login], check=True)
