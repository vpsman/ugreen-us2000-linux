"""Run the late shutdown hook against private files and fake NUT programs."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from nut.render import render

HERE = Path(__file__).resolve().parent


class NutTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.config = root / "nut"
        render(self.config)
        self.log = root / "commands"
        self.log.touch()
        self.flag = root / "flag"
        self.monitor = self.config / "upsmon.conf"
        self.monitor.write_text(self.monitor.read_text().replace(
            "/run/nut-ugreen-powerdown", str(self.flag)))
        # Substitute the full paths in a disposable copy. Never run the host hook.
        script = (HERE / "nut/nut-ugreen").read_text()
        for old, new in [("/etc/nut", self.config), ("/run/nut-ugreen-powerdown", self.flag),
                         ("/usr/local/ups/sbin", root), ("/usr/local/ups/bin", root)]:
            self.assertIn(old, script)
            script = script.replace(old, str(new))
        self.hook = root / "test-hook"
        self.hook.write_text(script)
        for name, body in {
            "upsmon": 'test "$*" = "-K" && test "$(cat "$flag")" = valid',
            "upsdrvctl": 'echo "$*" >> "$log"',
            "usbhid-ups": 'exit 99',
        }.items():
            app = root / name
            app.write_text("#!/bin/sh\n" + body + "\n")
            app.chmod(0o700)

    def hook_result(self, action):
        return subprocess.run(["/bin/sh", self.hook, action], capture_output=True,
                              env={"PATH": "/usr/bin:/bin", "flag": str(self.flag),
                                   "log": str(self.log)})

    def test_render_private_and_no_overwrite(self):
        self.assertEqual(self.config.stat().st_mode & 0o077, 0)
        for file in self.config.iterdir():
            self.assertEqual(file.stat().st_mode & 0o077, 0)
        key = (self.config / "upsd.users").read_text().splitlines()[1].split()[-1]
        self.assertRegex(key, r"^[a-f0-9]{64}$")
        self.assertIn(f" monuser {key} master", self.monitor.read_text())
        with self.assertRaises(FileExistsError):
            render(self.config)
        other = self.config.parent / "second"
        render(other)
        self.assertNotIn(key, (other / "upsmon.conf").read_text())

    def test_dry_run(self):
        result = self.hook_result("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), "-t -DD shutdown ugreen-ups\n")

    def test_check_refuses_bad_config_or_pending_flag(self):
        for file, old, new in [
            (self.monitor, " master", " secondary"),
            (self.monitor, "POWERDOWNFLAG", "#POWERDOWNFLAG"),
            (self.config / "ups.conf", "shutdown.return", "shutdown.stayoff"),
            (self.config / "ups.conf", "[ugreen-ups]", "[other]"),
        ]:
            original = file.read_text()
            file.write_text(original.replace(old, new))
            self.assertNotEqual(self.hook_result("check").returncode, 0)
            file.write_text(original)
        self.flag.write_text("valid")
        self.assertNotEqual(self.hook_result("check").returncode, 0)
        self.assertEqual(self.log.read_text(), "")

    def test_only_flagged_poweroff_calls_controller(self):
        self.assertEqual(self.hook_result("poweroff").returncode, 0)
        self.flag.write_text("invalid")
        self.assertEqual(self.hook_result("poweroff").returncode, 0)
        self.flag.write_text("valid")
        for action in ["reboot", "kexec", "halt", ""]:
            self.assertEqual(self.hook_result(action).returncode, 0)
        self.assertEqual(self.log.read_text(), "")
        self.assertEqual(self.hook_result("poweroff").returncode, 0)
        self.assertEqual(self.log.read_text(), "shutdown ugreen-ups\n")
