import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from czhub import config, installer as I  # noqa: E402
from czhub.gui import keys  # noqa: E402

ELF_ARM64 = b"\x7fELF\x02\x01\x01" + b"\0" * 11 + (183).to_bytes(2, "little") + b"\0" * 40
ELF_AMD64 = b"\x7fELF\x02\x01\x01" + b"\0" * 11 + (62).to_bytes(2, "little") + b"\0" * 40


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = [mock.patch.object(config, "CACHE_DIR", os.path.join(self.d, "cache")),
                  mock.patch.object(config, "CONFIG_DIR", os.path.join(self.d, "cfg"))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def file(self, name, data):
        path = os.path.join(self.d, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def asset(self, path, digest=True):
        a = {"name": os.path.basename(path), "url": "file://" + path,
             "size": os.path.getsize(path)}
        if digest:
            a["digest"] = "sha256:" + hashlib.sha256(open(path, "rb").read()).hexdigest()
        return a


class TestPick(Base):
    def test_ranking_and_filtering(self):
        names = ["app_1.0_arm64.deb", "app_1.0_amd64.deb", "app_1.0_arm64.deb.sha256",
                 "app-linux-aarch64", "app-darwin-arm64", "src.tar.gz", "firmware.bin",
                 "tool.py", "app_1.0_all.deb", "app-dbg_1.0_arm64.deb", "App.exe"]
        got = [(c["kind"], c["asset"]["name"]) for c in I.pick([{"name": n} for n in names],
                                                                 "arm64", "app")]
        self.assertEqual(got[0], ("deb", "app_1.0_arm64.deb"))
        self.assertEqual(got[1], ("deb", "app_1.0_all.deb"))
        kinds = dict((n, k) for k, n in got)
        self.assertEqual(kinds["app-linux-aarch64"], "bin")
        self.assertEqual(kinds["tool.py"], "py")
        for bad in ("app_1.0_amd64.deb", "app-darwin-arm64", "src.tar.gz", "firmware.bin",
                    "App.exe", "app_1.0_arm64.deb.sha256"):
            self.assertNotIn(bad, kinds)

    def test_deb_version(self):
        self.assertEqual(I.deb_version("v1.2.3"), "1.2.3")
        self.assertEqual(I.deb_version("release-2024.1"), "2024.1")
        self.assertTrue(I.deb_version("nightly").startswith("0~"))

    def test_wrap_name(self):
        self.assertEqual(I.wrap_name("RIAL0", "Dual_Radio"), "czgh-rial0-dual-radio")


class TestChecks(Base):
    def test_digest_good_and_bad(self):
        p = self.file("x-linux-arm64", ELF_ARM64)
        path, verified, _ = I.download(self.asset(p))
        self.assertTrue(verified and os.path.exists(path))
        bad = dict(self.asset(p), digest="sha256:" + "0" * 64)
        with self.assertRaises(I.InstallError):
            I.download(bad)
        _, verified, _ = I.download(self.asset(p, digest=False))
        self.assertFalse(verified)

    def test_elf_cpu_check(self):
        self.assertTrue(I.elf_arch_ok(self.file("a", ELF_ARM64), "arm64")[0])
        ok, why = I.elf_arch_ok(self.file("b", ELF_AMD64), "arm64")
        self.assertFalse(ok)
        self.assertIn("amd64", why)
        self.assertFalse(I.elf_arch_ok(self.file("c", b"#!/bin/sh\n"), "arm64")[0])
        with self.assertRaises(I.InstallError):
            I.check(self.file("d", ELF_AMD64), "bin", "arm64")

    def test_deb_arch_and_name_checks(self):
        stage = os.path.join(self.d, "stage")
        os.makedirs(stage + "/DEBIAN")
        with open(stage + "/DEBIAN/control", "w") as f:
            f.write("Package: other\nVersion: 1.0\nArchitecture: amd64\n"
                    "Maintainer: t <t@t>\nDescription: t\n")
        deb = os.path.join(self.d, "x.deb")
        subprocess.run(["dpkg-deb", "--root-owner-group", "-b", stage, deb],
                       check=True, capture_output=True)
        with self.assertRaises(I.InstallError):
            I.check(deb, "deb", "arm64")
        info = I.check(deb, "deb", "amd64", expect_package="app")
        self.assertEqual(info["package"], "other")
        self.assertTrue(info["warnings"])

    def test_wrap_builds_valid_deb(self):
        p = self.file("tool-linux-arm64", ELF_ARM64)
        with mock.patch.object(I, "system_arch", return_value="arm64"):
            deb, pkg = I.wrap(p, "bin", "dev", "Tool", "v2.0", title="Tool")
        info = I.deb_info(deb)
        self.assertEqual((info["Package"], info["Version"], info["Architecture"]),
                         ("czgh-dev-tool", "2.0", "arm64"))
        files = subprocess.run(["dpkg-deb", "-c", deb], capture_output=True, text=True).stdout
        for want in ("applications/czgh-dev-tool.desktop", "bin/czgh-dev-tool",
                     "apps/czgh-dev-tool/tool-linux-arm64"):
            self.assertIn(want, files)

    def test_tracking(self):
        I.track("p", repo="o/r", tag="v1")
        self.assertEqual(I.tracked()["p"]["repo"], "o/r")
        I.untrack("p")
        self.assertEqual(I.tracked(), {})

    def test_no_root_gives_clear_error(self):
        with mock.patch("os.geteuid", return_value=1000), \
             mock.patch("shutil.which", return_value=None):
            with self.assertRaises(I.InstallError) as cm:
                I.root_cmd(["dpkg", "-i", "x"])
        self.assertIn("admin rights", str(cm.exception))


@unittest.skipUnless(os.geteuid() == 0 and os.environ.get("CZHUB_TEST_INSTALL"),
                     "set CZHUB_TEST_INSTALL=1 and run as root to test real installs")
class TestRealInstall(Base):
    def test_install_run_remove(self):
        p = self.file("hello-linux-" + {"amd64": "x86_64", "arm64": "aarch64"}.get(
            I.system_arch(), I.system_arch()), open("/bin/true", "rb").read())
        cand = I.pick([self.asset(p)], I.system_arch())[0]
        res = I.install_candidate(cand, "czhub-test", "hello", "v1.0.0", title="Hello")
        pkg = res["package"]
        self.assertEqual(subprocess.run([f"/usr/share/APPLaunch/bin/{pkg}"]).returncode, 0)
        I.uninstall(pkg, [])
        self.assertFalse(os.path.exists(f"/usr/share/APPLaunch/bin/{pkg}"))


class TestTypingKeys(unittest.TestCase):
    def test_repo_characters(self):
        t = lambda code, shift=False: keys.translate(code, shift, typing=True)  # noqa: E731
        self.assertEqual(t(keys.KEY_SLASH), "char:/")
        self.assertEqual(t(keys.KEY_DOT), "char:.")
        self.assertEqual(t(12, True), "char:_")
        self.assertEqual(t(12), "char:-")
        self.assertEqual(t(keys.KEY_SEMICOLON, True), "char::")

    def test_i2c_keyboard_is_builtin(self):
        """A keyboard on the I2C bus gets the Sym table even under another name."""
        from unittest import mock
        devs = [("/dev/input/event7", "some-keypad", 0x18), ("/dev/input/event8", "USB KB", 0x03)]
        with mock.patch.object(keys, "_input_devices", return_value=devs), \
                mock.patch.dict(os.environ, {"CZHUB_KEYMAP": ""}):
            self.assertTrue(keys.is_builtin("/dev/input/event7"))
            self.assertFalse(keys.is_builtin("/dev/input/event8"))
        with mock.patch.dict(os.environ, {"CZHUB_KEYMAP": "pc"}):
            self.assertFalse(keys.is_builtin("/dev/input/event7"))

    def test_cardputer_sym_layer(self):
        """Built-in keyboard: Sym symbols arrive as the driver's own codes."""
        t = lambda code: keys.translate(code, typing=True, builtin=True)  # noqa: E731
        self.assertEqual(t(92), "char:/")   # Sym+N
        self.assertEqual(t(91), "char:.")
        self.assertEqual(t(70), "char:_")
        self.assertEqual(t(71), "char:-")
        self.assertEqual(t(80), "char::")
        self.assertEqual(t(53), "char:(")   # not '/' on this keyboard
        self.assertEqual(t(93), "help")
        self.assertEqual(t(35), "char:h")   # plain letters unchanged
        self.assertEqual(len(keys.CP0_SYM), 32)
        # Outside text fields Sym ; . , / still move
        nav = lambda code: keys.translate(code, builtin=True)  # noqa: E731
        self.assertEqual([nav(79), nav(91), nav(90), nav(92)], ["up", "down", "left", "right"])
        # A USB keyboard keeps the PC layout
        self.assertEqual(keys.translate(26, typing=True), None)
        self.assertEqual(keys.translate(keys.KEY_SLASH, typing=True), "char:/")


if __name__ == "__main__":
    unittest.main()
