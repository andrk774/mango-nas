"""Produce an amd64 dual boot net installer with a local, audited payload."""

import argparse
import gzip
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from contextlib import chdir

ROOT = Path(__file__).resolve().parents[1]
BASE_HASH = "d69ef04351f88be12f06a226a5b798d561ad4fa317e4ec74f4cce6a621ff9b1e"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(base, image, output):
    if sha(base) != BASE_HASH:
        raise ValueError("Проверьте SHA256 исходного mini.iso")
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        payload = work / "payload"
        dist = payload / "mango/dist"
        dist.mkdir(parents=True)
        for path in (
            "compose.yaml",
            ".env.example",
            "Caddyfile",
            "README.md",
            "catalog.py",
            "hostctl.py",
            "native.py",
        ):
            shutil.copyfile(ROOT / path, dist / path)
        for name in ("installer", "docs"):
            for src in (ROOT / name).iterdir():
                if src.is_file() and src.suffix in {
                    ".md",
                    ".service",
                    ".timer",
                    ".sh",
                    ".cfg",
                }:
                    (dist / name).mkdir(exist_ok=True)
                    shutil.copyfile(src, dist / name / src.name)
        shutil.copyfile(image, dist / "image.tar.gz")
        (dist / "image.sha256").write_text(sha(image) + "  image.tar.gz\n")
        shutil.copyfile(ROOT / "installer/preseed.cfg", payload / "preseed.cfg")
        shutil.copyfile(ROOT / "installer/late.sh", payload / "mango/late.sh")
        for rel in ("menu.cfg", "txt.cfg", "boot/grub/grub.cfg", "initrd.gz"):
            subprocess.run(
                [
                    "xorriso",
                    "-osirrox",
                    "on",
                    "-indev",
                    base,
                    "-extract",
                    "/" + rel,
                    work / Path(rel).name,
                ],
                check=True,
            )
        bios = work / "bios"
        bios.write_text(
            """label mango
    menu label ^Mango NAS 0.2.1  -  Install (network required)
    menu default
    kernel linux
    append vga=788 initrd=mango.gz --- quiet
"""
            + (work / "txt.cfg").read_text()
        )
        menu = work / "menu"
        menu.write_text(
            (work / "menu.cfg")
            .read_text()
            .replace(
                "Debian GNU/Linux installer menu (BIOS mode)",
                "Mango NAS   |   Debian 13   |   BIOS",
            )
        )
        efi = work / "efi"
        grub = (work / "grub.cfg").read_text()
        index = grub.index("menuentry 'Install'")
        efi.write_text(
            grub[:index]
            + """menuentry 'Mango NAS 0.2.1  -  Install (network required)' {
    set background_color=black
    linux /linux vga=788 --- quiet
    initrd /mango.gz
}
"""
            + grub[index:]
        )
        # Linux initramfs supports concatenated compressed newc archives.
        mango = work / "mango.gz"
        shutil.copyfile(work / "initrd.gz", mango)
        with chdir(payload), gzip.open(mango, "ab", compresslevel=1) as archive:
            files = b"".join(
                str(p).encode() + b"\0" for p in sorted(Path(".").rglob("*"))
            )
            packed = subprocess.run(
                ["cpio", "--null", "-o", "-H", "newc", "--owner=0:0"],
                input=files,
                stdout=subprocess.PIPE,
                check=True,
            )
            archive.write(packed.stdout)
        subprocess.run(
            [
                "xorriso",
                "-indev",
                base,
                "-outdev",
                output,
                "-volid",
                "MANGO_NAS_02",
                "-map",
                menu,
                "/menu.cfg",
                "-map",
                bios,
                "/txt.cfg",
                "-map",
                efi,
                "/boot/grub/grub.cfg",
                "-map",
                mango,
                "/mango.gz",
                "-boot_image",
                "any",
                "replay",
                "-commit",
            ],
            check=True,
        )
    print(sha(output), output.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("mini", "image", "output"):
        parser.add_argument(arg, type=lambda s: Path(s).resolve())
    args = parser.parse_args()
    build(args.mini, args.image, args.output)
