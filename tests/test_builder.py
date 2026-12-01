import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from czhub import builder, config, installer  # noqa: E402
from czhub.installer import InstallError  # noqa: E402

APPBUILDER_SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..", "cardputerzero",
                                 "appbuilder", "examples", "Python_FrameBuffer_HelloWorld")


def make_project(root, layout="packaging", name="demo-app", depends="", arch="", extra=""):
    """A tiny project using the CardputerZero packaging convention."""
    pkg = os.path.join(root, layout)
    os.makedirs(pkg)
    with open(os.path.join(root, "main.sh"), "w") as f:
        f.write("#!/bin/sh\necho hello-from-source\n")
    with open(os.path.join(pkg, "meta.env"), "w") as f:
        f.write(f'PKG_NAME="{name}"\nPKG_VERSION="0.0.1"\nPKG_REVISION="dev1"\n'
                f'PKG_DESC="Demo app"\nPKG_DEPENDS="{depends}"\nAPP_NAME="Demo App"\n'
                f'APP_EXEC=/usr/share/APPLaunch/apps/{name}/main.sh\nAPP_TERMINAL=true\n'
                + (f'PKG_ARCH="{arch}"\n' if arch else "") + extra)
    with open(os.path.join(pkg, "build.sh"), "w") as f:
        f.write('#!/bin/bash\nset -e\necho "built $PKG_NAME $PKG_VERSION" > build-stamp\n')
    with open(os.path.join(pkg, "stage.sh"), "w") as f:
        f.write('#!/bin/bash\nset -euo pipefail\nmkdir -p "$STAGE$APP_INSTALL_DIR"\n'
                'cp main.sh build-stamp "$STAGE$APP_INSTALL_DIR/"\n')
    with open(os.path.join(pkg, "postinst"), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    return pkg


def tarball(src_dir, out, top="demo-app-1.2.3"):
    with tarfile.open(out, "w:gz") as tf:
        tf.add(src_dir, arcname=top)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = [mock.patch.object(config, "CACHE_DIR", os.path.join(self.d, "cache")),
                  mock.patch.object(config, "CONFIG_DIR", os.path.join(self.d, "cfg")),
                  mock.patch.dict(os.environ, {"CZHUB_ARCH": installer.system_arch()})]
        for p in self.p:
            p.start()
        os.makedirs(os.path.join(self.d, "cache", "src"))

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)


class TestBuild(Base):
    def test_appbuilder_layout_and_version_from_tag(self):
        root = os.path.join(self.d, "proj")
        make_project(root)
        log = []
        deb, pkg, ver = builder.build_deb(root, "v1.2.3", log=log)
        self.assertEqual((pkg, ver), ("demo-app", "1.2.3-dev1"))
        info = installer.deb_info(deb)
        self.assertEqual(info["Version"], "1.2.3-dev1")
        files = subprocess.run(["dpkg-deb", "-c", deb], capture_output=True, text=True).stdout
        for want in ("applications/demo-app.desktop", "apps/demo-app/main.sh",
                     "apps/demo-app/build-stamp"):
            self.assertIn(want, files)
        ctrl = subprocess.run(["dpkg-deb", "-I", deb], capture_output=True, text=True).stdout
        self.assertIn("postinst", ctrl)

    def test_scripts_packaging_layout_runs_from_repo_root(self):
        root = os.path.join(self.d, "repo")
        make_project(root, layout="scripts/packaging", name="rj-like")
        deb, pkg, _ = builder.build_deb(root, "v2.0.0")
        self.assertEqual(pkg, "rj-like")  # stage.sh found main.sh in the repo root

    def test_build_failure_has_log(self):
        root = os.path.join(self.d, "bad")
        pkg = make_project(root)
        with open(os.path.join(pkg, "build.sh"), "w") as f:
            f.write("#!/bin/bash\necho 'gcc: not found' >&2\nexit 1\n")
        log = []
        with self.assertRaises(InstallError) as cm:
            builder.build_deb(root, "v1", log=log)
        self.assertIn("build.sh failed", str(cm.exception))
        self.assertTrue(any("gcc: not found" in line for line in log))

    def test_missing_packaging_and_bad_meta(self):
        root = os.path.join(self.d, "none")
        os.makedirs(root)
        with self.assertRaises(InstallError):
            builder.build_deb(root, "v1")
        root2 = os.path.join(self.d, "badname")
        make_project(root2, name="Bad Name!")
        with self.assertRaises(InstallError):
            builder.build_deb(root2, "v1")

    def test_wrong_arch_refused(self):
        root = os.path.join(self.d, "arch")
        other = "armhf" if installer.system_arch() != "armhf" else "amd64"
        make_project(root, arch=other)
        with self.assertRaises(InstallError):
            builder.build_deb(root, "v1")

    def test_unsafe_tarball_rejected(self):
        bad = os.path.join(self.d, "evil.tar.gz")
        with tarfile.open(bad, "w:gz") as tf:
            data = b"x"
            ti = tarfile.TarInfo("../../escape.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        with self.assertRaises(Exception):
            builder.extract(bad)
        self.assertFalse(os.path.exists(os.path.join(self.d, "escape.txt")))

    @unittest.skipUnless(os.path.isdir(APPBUILDER_SAMPLE), "AppBuilder checkout not present")
    def test_m5stack_python_example_builds(self):
        root = os.path.join(self.d, "fb")
        shutil.copytree(APPBUILDER_SAMPLE, root)
        with mock.patch.dict(os.environ, {"CZHUB_ARCH": "arm64"}):
            deb, pkg, ver = builder.build_deb(root, "v0.2")
        self.assertEqual((pkg, ver), ("py-fb-hello", "0.2-m5stack1"))
        self.assertEqual(installer.deb_info(deb)["Architecture"], "arm64")

    def test_branch_build_version(self):
        root = os.path.join(self.d, "br")
        make_project(root)
        head = {"branch": "main", "sha": "f07d36f0abc", "date": "2026-11-27", "message": "x"}
        deb, pkg, ver = builder.build_deb(root, None, version_suffix=builder.branch_suffix(head))
        self.assertEqual(ver, "0.0.1+git20261127.f07d36f-dev1")
        r = subprocess.run(["dpkg", "--compare-versions", ver, "gt", "0.0.1-dev1"])
        self.assertEqual(r.returncode, 0)

    def test_download_and_extract(self):
        src = os.path.join(self.d, "proj")
        make_project(src)
        tb = tarball(src, os.path.join(self.d, "src.tgz"))
        path = builder.download_source("o", "r", "v1.2.3", url="file://" + tb)
        work, root = builder.extract(path)
        self.assertTrue(os.path.isfile(os.path.join(root, "packaging", "meta.env")))


@unittest.skipUnless(os.geteuid() == 0 and os.environ.get("CZHUB_TEST_INSTALL"),
                     "set CZHUB_TEST_INSTALL=1 and run as root to test real installs")
class TestRealSourceInstall(Base):
    def test_build_install_run_remove(self):
        src = os.path.join(self.d, "proj")
        make_project(src, name="czhub-src-test")
        tb = tarball(src, os.path.join(self.d, "src.tgz"))
        steps = []
        res = builder.install_from_source("o", "r", "v1.2.3", url="file://" + tb,
                                          step=steps.append)
        self.assertEqual(steps, ["download", "check", "build", "package", "install", "done"])
        self.assertEqual(res["version"], "1.2.3-dev1")
        out = subprocess.run(["/usr/share/APPLaunch/apps/czhub-src-test/main.sh"],
                             capture_output=True, text=True).stdout
        self.assertIn("hello-from-source", out)
        self.assertEqual(installer.tracked()["czhub-src-test"]["kind"], "source")
        installer.uninstall("czhub-src-test", [])
        self.assertFalse(os.path.exists("/usr/share/APPLaunch/apps/czhub-src-test"))


if __name__ == "__main__":
    unittest.main()
