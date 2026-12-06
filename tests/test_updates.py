import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from czhub import config, installer, service  # noqa: E402

REG = {"apps": [
    {"title": "DualRadio", "version": "1.4.2", "source_repo": "https://github.com/RIAL0/DualRadio",
     "download": {"package": "dualradio"}},
    {"title": "MagScan", "version": "1.0.2", "source_repo": "https://github.com/nerdosity/magscan",
     "download": {"package": "magscan"}},
    {"title": "NotInstalled", "version": "1.0", "source_repo": "https://github.com/a/b",
     "download": {"package": "notinstalled"}}]}
RELS = {"RIAL0/DualRadio": {"tag_name": "v1.5.0", "assets": []},
        "nerdosity/magscan": {"tag_name": "1.0.2", "assets": []},
        "a/b": {"tag_name": "v9", "assets": []},
        "dev/tool": {"tag_name": "v2.0.0", "assets": []}}
INSTALLED = {"dualradio": "1.4.0", "magscan": "1.0.2", "czgh-dev-tool": "1.0.0"}


class UpdatesBase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        reg = os.path.join(self.d, "reg.json")
        with open(reg, "w") as f:
            json.dump(REG, f)
        self.report = os.path.join(self.d, "system", "updates.json")
        self.patches = [
            mock.patch.object(config, "CACHE_DIR", os.path.join(self.d, "cache")),
            mock.patch.object(config, "CONFIG_DIR", os.path.join(self.d, "cfg")),
            mock.patch.object(config, "CONFIG_FILE", os.path.join(self.d, "none.json")),
            mock.patch.object(service, "SYSTEM_REPORT", self.report),
            mock.patch.object(service, "installed_all", return_value=dict(INSTALLED)),
            mock.patch("czhub.github.GitHub.latest_release",
                       side_effect=lambda o, r: RELS[f"{o}/{r}"]),
            mock.patch.dict(os.environ, {"CZHUB_REGISTRY_URL": reg}),
            mock.patch("czhub.github.GitHub.file_exists", return_value=False),
            mock.patch.object(installer, "_user_config_dirs",
                              side_effect=lambda: [os.path.join(self.d, "cfg")]),
            # Keep the real /usr/share/APPLaunch out: these tests are about the
            # store and czhub's own installs. See tests/test_device_apps.py.
            mock.patch.object(installer, "launcher_apps", return_value={}),
            mock.patch.object(installer, "deb_homepages", return_value={}),
        ]
        for p in self.patches:
            p.start()
        installer.track("czgh-dev-tool", repo="dev/tool", tag="v1.0.0", title="Tool")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def hub(self, system=False):
        h = service.Hub(system=system)
        h.load_apps(force=True)
        h.check_installed(force=True)
        return h


class TestUpdates(UpdatesBase):
    def test_finds_store_and_github_installs(self):
        h = self.hub()
        names = sorted(a["package"] for a in h.updates())
        self.assertEqual(names, ["czgh-dev-tool", "dualradio"])  # magscan is current

    def test_report_written_and_read(self):
        h = self.hub()
        r = h.write_report(self.report)
        self.assertEqual(r["count"], 2)
        self.assertEqual(oct(os.stat(self.report).st_mode & 0o777), "0o644")
        self.assertEqual(service.Hub.read_report()["count"], 2)

    def test_skip_version_and_newer_release_unskips(self):
        h = self.hub()
        dual = next(a for a in h.apps if a["package"] == "dualradio")
        h.skip_version(dual)
        self.assertEqual(h.status(dual), service.SKIPPED)
        self.assertEqual(len(h.updates()), 1)
        # report refreshed right away (user report is newest)
        self.assertEqual(service.Hub.read_report()["count"], 1)
        # a newer tag comes out: reminders come back
        RELS["RIAL0/DualRadio"] = {"tag_name": "v1.6.0", "assets": []}
        try:
            h.release(dual, force=True)
            self.assertEqual(h.status(dual), service.UPDATE)
        finally:
            RELS["RIAL0/DualRadio"] = {"tag_name": "v1.5.0", "assets": []}

    def test_installing_clears_skip(self):
        installer.skip("dualradio", "v1.5.0")
        installer.track("dualradio", repo="RIAL0/DualRadio", tag="v1.5.0")
        self.assertNotIn("dualradio", installer.skipped())

    def test_cli_check_updates(self):
        from czhub import cli
        with mock.patch("os.geteuid", return_value=0):
            self.assertEqual(cli.main(["check-updates", "--quiet", "--system"]), 0)
        with open(self.report) as f:
            self.assertEqual(json.load(f)["count"], 2)


class TestProfileNotice(unittest.TestCase):
    def test_notice_reads_count(self):
        import subprocess
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, ".cache", "czhub"))
        with open(os.path.join(d, ".cache", "czhub", "updates.json"), "w") as f:
            f.write('{\n "ts": 9999999999,\n "count": 3\n}\n')
        script = os.path.join(os.path.dirname(__file__), "..", "packaging", "czhub-profile.sh")
        out = subprocess.run(["bash", "-ic", f". {script}"], capture_output=True, text=True,
                             env={"HOME": d, "PATH": os.environ["PATH"]}).stdout
        self.assertIn("3 app updates available", out)
        shutil.rmtree(d)


class TestNoticeToggle(unittest.TestCase):
    def test_bashrc_block_added_and_removed_cleanly(self):
        from czhub import notice
        d = tempfile.mkdtemp()
        rc = os.path.join(d, ".bashrc")
        with open(rc, "w") as f:
            f.write("alias ll='ls -l'\n")
        with mock.patch.dict(os.environ, {"HOME": d}):
            self.assertTrue(notice.set_enabled(True))
            self.assertTrue(notice.set_enabled(True))  # idempotent
            with open(rc) as f:
                self.assertEqual(f.read().count(notice.START), 1)
            self.assertFalse(notice.set_enabled(False))
            with open(rc) as f:
                self.assertEqual(f.read(), "alias ll='ls -l'\n")
        shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()


class TestPrePort(UpdatesBase):
    """RaspyJack case: release v1.0.7 predates the CardputerZero port (no
    packaging at the tag), but main has packaging. Not an update."""

    def test_old_release_line_is_not_an_update(self):
        def exists(o, r, path, ref=None):
            return o == "RIAL0" and ref is None and path == "packaging/meta.env"
        with mock.patch("czhub.github.GitHub.file_exists", side_effect=exists):
            h = service.Hub()
            h.load_apps(force=True)
            ups = h.check_installed(force=True)
        dual = next(a for a in h.apps if a["package"] == "dualradio")
        self.assertEqual(h.status(dual), service.PRE_PORT)
        self.assertNotIn("dualradio", [a["package"] for a in ups])
        rel = h.cached_release(dual)
        self.assertEqual((rel["buildable"], rel["main_buildable"]), (None, "packaging"))

    def test_cached_result_from_older_czhub_is_rechecked(self):
        h = service.Hub()
        h.load_apps(force=True)
        h.check_installed(force=True)
        dual = next(a for a in h.apps if a["package"] == "dualradio")
        rel = h.cached_release(dual)
        rel.pop("main_buildable", None)
        rel["buildable"] = None  # what czhub 0.5.0 cached
        rel.pop("pre_port", None)
        with mock.patch("czhub.github.GitHub.file_exists",
                        side_effect=lambda o, r, p, ref=None: ref is None):
            h.buildable(dual)
        self.assertTrue(rel["pre_port"])


class TestFlakyNetwork(UpdatesBase):
    def test_one_timeout_doesnt_stop_the_check(self):
        def flaky(o, r):
            if r == "DualRadio":
                raise TimeoutError("_ssl.c:1012: The handshake operation timed out")
            return RELS[f"{o}/{r}"]
        with mock.patch("czhub.github.GitHub.latest_release", side_effect=flaky):
            h = service.Hub()
            h.load_apps(force=True)
            ups = h.check_installed(force=True)
        self.assertEqual([a["package"] for a in ups], ["czgh-dev-tool"])
        self.assertEqual(h.check_errors, [("DualRadio", "network")])
        self.assertEqual(h.write_report(self.report)["failed"], ["DualRadio"])

    def test_all_offline_raises(self):
        with mock.patch("czhub.github.GitHub.latest_release",
                        side_effect=TimeoutError("timed out")):
            h = service.Hub()
            h.load_apps(force=True)
            with self.assertRaises(OSError):
                h.check_installed(force=True)

    def test_get_retries_then_succeeds(self):
        from czhub import http
        calls = []

        def fake(*a):
            calls.append(1)
            if len(calls) < 3:
                raise TimeoutError("handshake timed out")
            return {"ok": True}
        with mock.patch.object(http, "_request_json", side_effect=fake), \
             mock.patch.object(http.time, "sleep"):
            self.assertEqual(http.request_json("https://x"), {"ok": True})
        self.assertEqual(len(calls), 3)
