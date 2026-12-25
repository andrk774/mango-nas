"""Offline checks for the dedicated host. No access to block devices."""

from datetime import datetime
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import hostctl as h
import native as n


class Host(unittest.TestCase):
    def test_workspace_install(self):
        with (
            patch.object(h, "app_state", side_effect=["missing", "missing", "running"]),
            patch.object(n, "call", return_value="other") as inspect,
            patch.object(h.subprocess, "run") as run,
        ):
            with self.assertRaises(ValueError):
                h.run_app("workspace", "install")
            run.assert_not_called()
            inspect.return_value = "0.1.0"
            self.assertTrue(h.run_app("workspace", "install"))
            cmd = run.call_args.args[0]
            for arg in (
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                "127.0.0.1:18455:8460",
                "type=volume,src=mango-store-workspace,dst=/state",
            ):
                self.assertIn(arg, cmd)
            self.assertNotIn("docker.sock", " ".join(cmd))

    def test_pool(self):
        paths = ["/dev/disk/by-id/ata-" + str(i) for i in range(5)]
        for layout, count in n.LAYOUTS.items():
            commands = n.pool_plan(layout, "tank", paths[:count])
            self.assertNotIn("--force", commands[0])
            self.assertEqual(commands[0][-count:], paths[:count])
            if layout.startswith("raid") and not layout.startswith("raidz"):
                self.assertEqual(commands[-1][-1], "/dev/md/tank")
            else:
                self.assertIn(layout, commands[0])
            with self.assertRaises(ValueError):
                n.pool_plan(layout, "tank", paths[: count - 1])
        for args in (["/dev/sda", "/dev/sdb"], paths[:1] * 2):
            with self.assertRaises(ValueError):
                n.pool_plan("mirror", "tank", args)
        with self.assertRaises(ValueError):
            n.pool_plan("mirror", "../etc", paths)

    def test_disk_safety(self):
        disk = dict(
            size=2**40,
            ro=False,
            rm=False,
            pttype=None,
            mountpoints=[None],
            fstype=None,
            name="test",
            serial="123",
        )
        n.check_empty(disk)
        for flag, value in dict(
            pttype="gpt",
            mountpoints=["/"],
            children=[{}],
            ro=True,
            rm=True,
            fstype="xfs",
        ).items():
            with self.assertRaises(ValueError):
                n.check_empty({**disk, flag: value})
        with (
            patch.object(n, "device", return_value=disk),
            patch.object(n, "call", return_value=""),
        ):
            with self.assertRaises(ValueError):
                n.inspect_disks(["one", "two"])

    def test_shares(self):
        samba, nfs, ssh = n.share_plan("family", "192.168.1.0/24", 1000, 1000)
        self.assertIn("valid users = nas_family", samba)
        self.assertIn("all_squash,anonuid=1000,anongid=1000", nfs)
        self.assertIn("DisableForwarding yes", ssh)
        for name, lan in [
            ("family", "0.0.0.0/0"),
            ("family", "10.0.0.0/8"),
            ("family", "8.8.8.8/32"),
            ("../bad", "10.0.0.0/24"),
        ]:
            with self.assertRaises(ValueError):
                n.share_plan(name, lan, 1000, 1000)

    def test_smart(self):
        self.assertIsNone(h.schedule(datetime(2026, 2, 1, 2)))
        self.assertEqual(h.schedule(datetime(2026, 2, 1, 3)), "long")
        self.assertEqual(h.schedule(datetime(2026, 2, 8, 2)), "short")
        self.assertIsNone(h.schedule(datetime(2026, 2, 9, 2)))
        with (
            tempfile.TemporaryDirectory() as f,
            patch.object(n, "CONFIG", Path(f)),
            patch.object(h, "SMART", Path(f) / "test"),
            patch.object(n, "device", return_value={"serial": "A"}) as device,
            patch.object(
                h, "smart_read", return_value={"smart_status": {"passed": True}}
            ),
            patch.object(h, "schedule", return_value="short"),
            patch.object(h.subprocess, "run") as run,
        ):
            h.save({"/fake/disk": {"serial": "A"}})
            run.return_value.returncode = 0
            self.assertIn("запущен", h.poll_disks()[0]["last"])
            h.poll_disks()
            run.assert_called_once()
            device.return_value = {"serial": "B"}
            self.assertTrue(h.poll_disks()[0]["error"])
            run.assert_called_once()

    def test_store_guard(self):
        with (
            patch.object(h, "app_state", return_value="conflict"),
            patch.object(h.subprocess, "run") as run,
        ):
            for key, action in [
                ("tools", "start"),
                ("other", "install"),
                ("tools", "exec"),
            ]:
                with self.assertRaises(ValueError):
                    h.run_app(key, action)
            run.assert_not_called()

    def test_wipefs_report_only(self):
        import shutil

        binary = shutil.which("wipefs")
        if not binary:
            self.skipTest("Требуется util-linux")
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / name for name in ("test1", "test2")]
            for file in paths:
                file.write_bytes(bytes(8192))

            def disk(path):
                return dict(
                    size=2**40,
                    ro=False,
                    rm=False,
                    pttype=None,
                    mountpoints=[None],
                    fstype=None,
                    name=path.name,
                    serial=path.name,
                )

            with patch.object(n, "device", side_effect=disk):
                self.assertEqual(len(n.inspect_disks(paths)), 2)
            self.assertTrue(all(file.read_bytes() == bytes(8192) for file in paths))
