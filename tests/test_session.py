"""Exercise opt-in/rollback with a fake compiler and launchd, never the live GUI."""

import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from session_agent import LoginItem


class LoginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "Library/Application Support/Example"
        root.mkdir(parents=True)
        self.item = LoginItem(root, "example.test.session")
        self.source = root.parent / "OpenskySession.swift"
        self.loaded = False
        self.launches = 0
        self.registration_fails = False
        self.connection = "closed"
        run = patch("session_agent.subprocess.run", side_effect=self.run_command)
        self.run_mock = run.start()
        self.addCleanup(run.stop)
        wait = patch("session_agent.time.sleep")
        wait.start()
        self.addCleanup(wait.stop)

    def run_command(self, command, **kwargs):
        def done(output=b"", code=0):
            return subprocess.CompletedProcess(command, code, output, b"")

        if command[0] == "/usr/bin/swiftc":
            Path(command[-1]).write_bytes(b"test executable")
            return done()
        if command[1] == "--status":
            self.assertEqual(command[2], str(self.item.root))
            return done(self.connection, 2 if self.connection == "inactive" else 0)
        self.assertEqual(command[0], "/bin/launchctl")
        if command[1] == "print":
            self.assertEqual(command[2], self.item.name)
            if not self.loaded:
                return done(code=113)
            return done(f"program = {self.item.binary}\nstate = running\n".encode())
        if command[1] == "bootstrap":
            self.assertFalse(self.loaded)
            self.assertEqual(command[-1], str(self.item.file))
            if self.registration_fails:
                return done(code=5)
            self.loaded = True
            self.launches += 1
            return done()
        if command[1] == "bootout":
            self.assertEqual(command[2], self.item.name)
            self.loaded = False
            return done()
        self.fail(f"unexpected command {command}")

    def test_opt_in_and_undo(self):
        item = self.item
        self.assertEqual(item.status(), "off")
        item.enable(self.source)
        self.assertEqual(item.status(), "closed")
        job = plistlib.loads(item.file.read_bytes())
        self.assertEqual(job["ProgramArguments"], [str(item.binary), "--watch", str(item.root)])
        self.assertTrue(job["RunAtLoad"])
        self.assertEqual(job["LimitLoadToSessionType"], "Aqua")
        for k in ("KeepAlive", "StartInterval", "EnvironmentVariables", "UserName"):
            self.assertNotIn(k, job)
        self.connection = "attached"
        item.enable(self.source)
        self.assertEqual(item.status(), "attached")
        self.assertEqual(self.launches, 1)
        item.disable()
        item.disable()
        self.assertFalse(self.loaded)
        self.assertFalse(item.file.exists())
        self.assertFalse(item.binary.exists())

    def test_registration_failure_rolls_back(self):
        self.registration_fails = True
        with self.assertRaises(RuntimeError):
            self.item.enable(self.source)
        self.assertFalse(self.loaded)
        self.assertFalse(self.item.binary.exists())
        self.assertFalse(self.item.file.exists())

    def test_changed_provider_stops_before_registration(self):
        self.connection = "inactive"
        with self.assertRaises(ValueError):
            self.item.enable(self.source)
        self.assertFalse(self.item.file.exists())
        self.assertFalse(self.item.binary.exists())
        self.assertEqual(self.launches, 0)

    def test_foreign_login_job_is_untouched(self):
        self.item.file.parent.mkdir()
        original = plistlib.dumps({"Label": self.item.label, "Program": "/bin/false"})
        self.item.file.write_bytes(original)
        with self.assertRaises(ValueError):
            self.item.enable(self.source)
        with self.assertRaises(ValueError):
            self.item.disable()
        self.assertEqual(self.item.file.read_bytes(), original)
        self.run_mock.assert_not_called()

    def test_existing_executable_is_preserved(self):
        self.item.binary.write_bytes(b"original")
        with self.assertRaises(ValueError):
            self.item.enable(self.source)
        self.assertEqual(self.item.binary.read_bytes(), b"original")
        self.assertFalse(self.item.file.exists())
