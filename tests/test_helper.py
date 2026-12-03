"""The root helper's checks, run as a normal user against a fake GitHub
and a fake dpkg. Nothing is installed."""
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from czhub import config, helper, installer as I


def serve_once(path, uid=1000):
    if os.path.exists(path):
        os.unlink(path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)

    def run():
        conn, _ = srv.accept()
        with mock.patch.object(helper, "peer_uid", return_value=uid):
            try:
                helper.serve(conn)
            except Exception:
                pass
        conn.close()
        srv.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sock = os.path.join(self.tmp, "h.sock")
        self.state = os.path.join(self.tmp, "state.json")
        self.script = os.path.join(self.tmp, "tool.py")
        with open(self.script, "w") as f:
            f.write("print('hi')\n")
        p = [mock.patch.object(config, "CACHE_DIR", os.path.join(self.tmp, "cache")),
             mock.patch.object(config, "CONFIG_DIR", os.path.join(self.tmp, "conf")),
             mock.patch.object(helper, "STATE", self.state),
             mock.patch.object(helper, "LOCK", os.path.join(self.tmp, "lock")),
             mock.patch.object(helper, "_protected", return_value=False),
             mock.patch.object(I, "install_deb", side_effect=self.fake_install),
             mock.patch.object(helper, "fetch_release", side_effect=self.fake_release),
             mock.patch.object(I, "download", side_effect=self.fake_download)]
        for x in p:
            x.start()
            self.addCleanup(x.stop)
        self.installed = []

    def fake_release(self, repo, tag):
        return {"assets": [{"name": "tool.py", "url": "x", "size": 12},
                           {"name": "notes.txt", "url": "y", "size": 1}]}

    def fake_download(self, asset, progress=None, cancelled=lambda: False):
        if progress:
            progress(12, 12)
        import shutil
        dest = os.path.join(config.CACHE_DIR, "dl-" + asset["name"])
        os.makedirs(config.CACHE_DIR, exist_ok=True)
        shutil.copy(self.script, dest)
        return dest, True, "ab" * 32

    def fake_install(self, path, log):
        self.installed.append(os.path.basename(path))

    def ask(self, req, uid=1000, **kw):
        t = serve_once(self.sock, uid)
        try:
            return helper.call(req, path=self.sock, **kw)
        finally:
            t.join(5)


class TestHelper(Base):
    def test_installs_a_real_release_asset(self):
        steps = []
        res = self.ask({"op": "install", "repo": "o/r", "tag": "v1.0", "asset": "tool.py"},
                       step=steps.append)
        self.assertEqual(res["package"], "czgh-o-r")
        self.assertTrue(res["verified"])
        self.assertEqual(self.installed, ["czgh-o-r_1.0.deb"])
        self.assertIn("install", steps)
        self.assertIn("czgh-o-r", helper._load_state())

    def test_refuses_asset_not_in_release(self):
        with self.assertRaises(I.InstallError) as cm:
            self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "evil.deb"})
        self.assertIn("isn't in release", str(cm.exception))
        self.assertEqual(self.installed, [])

    def test_refuses_non_installable_asset(self):
        with self.assertRaises(I.InstallError):
            self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "notes.txt"})

    def test_refuses_bad_repo(self):
        with self.assertRaises(I.InstallError) as cm:
            self.ask({"op": "install", "repo": "../etc", "tag": "v1", "asset": "tool.py"})
        self.assertIn("Bad repo", str(cm.exception))

    def test_refuses_package_without_launcher(self):
        with mock.patch.object(helper, "_deb_is_app", return_value=False):
            with self.assertRaises(I.InstallError) as cm:
                self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "tool.py"})
        self.assertIn("isn't an APPLaunch app", str(cm.exception))
        self.assertEqual(self.installed, [])

    def test_refuses_system_package(self):
        with mock.patch.object(helper, "_protected", return_value=True):
            with self.assertRaises(I.InstallError) as cm:
                self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "tool.py"})
        self.assertIn("system package", str(cm.exception))

    def test_warning_needs_the_users_yes(self):
        warn = {"warnings": ["name differs"]}
        with mock.patch.object(I, "check", return_value=warn):
            with self.assertRaises(I.InstallError) as cm:
                self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "tool.py"},
                         confirm=lambda w: False)
            self.assertIn("Cancelled", str(cm.exception))
            self.assertEqual(self.installed, [])
            seen = []
            self.ask({"op": "install", "repo": "o/r", "tag": "v1", "asset": "tool.py"},
                     confirm=lambda w: seen.append(w) or True)
        self.assertEqual(seen, [["name differs"]])
        self.assertEqual(len(self.installed), 1)

    def test_system_users_are_refused(self):
        with self.assertRaises(I.InstallError) as cm:
            self.ask({"op": "ping"}, uid=33)
        self.assertIn("login user", str(cm.exception))

    def test_remove_only_apps(self):
        with mock.patch.object(helper, "_installed_is_app", return_value=False):
            with self.assertRaises(I.InstallError):
                self.ask({"op": "remove", "package": "openssh-server"})
        with mock.patch.object(helper, "_installed_is_app", return_value=True), \
             mock.patch.object(I, "uninstall_root") as rm:
            self.ask({"op": "remove", "package": "czgh-o-r"})
        rm.assert_called_once()

    def test_unknown_op(self):
        with self.assertRaises(I.InstallError):
            self.ask({"op": "shell", "cmd": "id"})

    def test_no_service_gives_clear_error(self):
        with self.assertRaises(I.InstallError) as cm:
            helper.call({"op": "ping"}, path=os.path.join(self.tmp, "missing.sock"))
        self.assertIn("installer service", str(cm.exception))

    def test_installer_uses_helper_when_not_root(self):
        cand = {"kind": "py", "asset": {"name": "tool.py"}}
        with mock.patch("os.geteuid", return_value=1000), \
             mock.patch.object(helper, "call", return_value={
                 "package": "czgh-o-r", "version": "1.0", "verified": True,
                 "sha256": "ab", "kind": "py", "wrapped": True, "log": []}) as call:
            res = I.install_candidate(cand, "o", "r", "v1.0", title="R")
        self.assertEqual(call.call_args[0][0]["op"], "install")
        self.assertEqual(res["package"], "czgh-o-r")
        self.assertIn("czgh-o-r", I.tracked())


if __name__ == "__main__":
    unittest.main()
