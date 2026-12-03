"""Finding the screen and keyboard as Gh0st OS asks, and a locked ~/.bashrc."""
import os
import stat
import tempfile
import unittest
from unittest import mock

from czhub import notice
from czhub.gui import display, keys


class TestDevices(unittest.TestCase):
    def test_screen_from_env_first(self):
        with mock.patch.dict(os.environ, {"LV_LINUX_FBDEV_DEVICE": "/dev/fb7",
                                          "APPLAUNCH_LINUX_FBDEV_DEVICE": "/dev/fb3"}):
            self.assertEqual(display.find_fb(), "/dev/fb7")
        env = {k: v for k, v in os.environ.items() if "FBDEV" not in k}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch("os.path.exists", side_effect=lambda p: p == "/dev/fb_lcd"):
            self.assertEqual(display.find_fb(), "/dev/fb_lcd")
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch("os.path.exists", return_value=False):
            self.assertEqual(display.find_fb(), "/dev/fb0")

    def test_keyboard_from_env_then_known_paths(self):
        with tempfile.NamedTemporaryFile() as f:
            with mock.patch.dict(os.environ, {"LV_LINUX_KEYBOARD_DEVICE": f.name}):
                self.assertEqual(keys._find_keyboards(), [f.name])
        env = {k: v for k, v in os.environ.items() if k != "LV_LINUX_KEYBOARD_DEVICE"}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch("os.path.exists", side_effect=lambda p: p == keys.CARDPUTER_KBD_NAMED):
            self.assertEqual(keys._find_keyboards(), [keys.CARDPUTER_KBD_NAMED])


@unittest.skipIf(os.geteuid() == 0, "root can write a read-only file")
class TestNotice(unittest.TestCase):
    def test_read_only_bashrc_says_what_to_do(self):
        home = tempfile.mkdtemp()
        rc = os.path.join(home, ".bashrc")
        open(rc, "w").close()
        os.chmod(rc, stat.S_IRUSR)
        with mock.patch.dict(os.environ, {"HOME": home}):
            with self.assertRaises(notice.ReadOnlyRc) as cm:
                notice.set_enabled(True)
            self.assertFalse(notice.enabled())
        self.assertIn("czhub notice on", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
