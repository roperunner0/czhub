import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image  # noqa: E402

from czhub import store, textfmt  # noqa: E402
from czhub.gui import keys  # noqa: E402
from czhub.gui.display import to_rgb565  # noqa: E402


def sim(keys_csv, *flags):
    from czhub.gui.__main__ import main
    out = tempfile.mkdtemp()
    rc = main(list(flags) + ["--sim", out, keys_csv])
    return rc, sorted(os.listdir(out))


class TestPieces(unittest.TestCase):
    def test_rgb565_exact(self):
        img = Image.new("RGB", (3, 1))
        img.putdata([(255, 0, 0), (0, 255, 0), (18, 52, 200)])
        want = b"".join((((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)).to_bytes(2, "little")
                        for r, g, b in img.getdata())
        self.assertEqual(to_rgb565(img), want)

    def test_key_translate(self):
        self.assertEqual(keys.translate(keys.KEY_UP), "up")
        self.assertEqual(keys.translate(keys.KEY_SEMICOLON), "up")      # Cardputer fallback
        self.assertEqual(keys.translate(35), "help")                      # H
        self.assertEqual(keys.translate(keys.KEY_SLASH, shift=True), "help")
        self.assertEqual(keys.translate(35, typing=True), "char:h")       # typing in search
        self.assertEqual(keys.translate(keys.KEY_ESC, typing=True), "back")

    def test_markdown(self):
        t = textfmt.plain("## Keys\n| a | b |\n|---|---|\n| 1 | 2 |\n![x](y) [l](u) **b**")
        self.assertEqual(t, "Keys\na  b\n1  2\nl b")

    def test_real_registry_schema(self):
        reg = {"schema_version": 2, "apps": [{
            "title": "DualRadio", "version": "1.4.2",
            "source_repo": "https://github.com/RIAL0/DualRadio",
            "author": {"github": "RIAL0", "display_name": "Ricardo"},
            "download": {"package": "dualradio", "url": "https://x/y.deb"}}]}
        a = store.normalise(reg)[0]
        self.assertEqual((a["package"], a["source"], a["publisher"], a["author"]),
                         ("dualradio", ("RIAL0", "DualRadio"), "RIAL0", "Ricardo"))


class TestScreens(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.environ["HOME"] = self.home
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.home, ".config")
        os.environ["XDG_CACHE_HOME"] = os.path.join(self.home, ".cache")

    def test_setup_flow(self):
        rc, frames = sim("enter,enter,enter,wait:3.5,__tick__,enter", "--setup", "--signed-out")
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(frames), 6)

    def test_every_menu_and_context_help(self):
        rc, frames = sim("enter,help,enter,back,back,enter,down,enter,back,back,back,"
                         "down,down,enter,search,char:t,enter,enter,down,enter,back,back,back,back,"
                         "down,enter,down,enter,no,back,down,enter,down,enter,back,back")
        self.assertEqual(rc, 0)
        self.assertGreater(len(frames), 20)

    def test_install_update_uninstall_flows(self):
        # update DualRadio, then open a no-installable app, a wrapped program, repo entry
        rc, frames = sim("enter,enter,enter,yes,wait:2.5,__tick__,enter,back,back,"
                         "down,down,enter,down,down,down,enter,enter,back,back,back,"
                         "down,enter,char:R,char:I,char:A,char:L,char:0,char:/,char:x,enter")
        self.assertEqual(rc, 0)
        self.assertGreater(len(frames), 15)

    def test_review_updates_and_settings(self):
        rc, frames = sim("enter,yes,yes,wait:2.5,__tick__,enter,search,enter,back,"
                         "down,down,down,down,enter,down,enter,enter,up,enter,enter")
        self.assertEqual(rc, 0)
        self.assertGreater(len(frames), 12)

    def test_build_from_source_flow(self):
        rc, frames = sim("enter,enter,enter,yes,wait:2.5,__tick__,enter,back,back,"
                         "yes,char:b,wait:2.5,__tick__,enter")
        self.assertEqual(rc, 0)
        self.assertGreater(len(frames), 8)

    def test_pre_port_and_build_latest(self):
        # installed list -> ZeroRadio (pre-port) -> Build latest -> confirm -> build
        rc, frames = sim("down,enter,end_of_list,up,enter,enter,yes,wait:2.5,__tick__,enter")
        self.assertEqual(rc, 0)

    def test_offline_and_no_client_id(self):
        self.assertEqual(sim("refresh,down,down,down,enter", "--offline")[0], 0)
        self.assertEqual(sim("enter,enter,enter,enter", "--setup", "--signed-out",
                             "--no-client-id", "--offline")[0], 0)


if __name__ == "__main__":
    unittest.main()
