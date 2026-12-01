import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image  # noqa: E402

from czhub import art, config, store  # noqa: E402


class ArtBase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = [mock.patch.object(config, "CACHE_DIR", os.path.join(self.d, "cache")),
                  mock.patch.object(config, "CONFIG_DIR", os.path.join(self.d, "cfg")),
                  mock.patch.object(art, "APPLAUNCH", os.path.join(self.d, "APPLaunch"))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def png(self, name, size=(64, 64), color=(200, 30, 30, 255)):
        path = os.path.join(self.d, name)
        Image.new("RGBA", size, color).save(path)
        return path

    def wait(self, a):
        for _ in range(100):
            if not a.busy():
                break
            time.sleep(0.02)
        a.pop_changed()


class TestArt(ArtBase):
    def test_downloads_icon_in_background_then_caches(self):
        a = art.Art()
        app = {"package": "x", "installed": None, "icon_url": "file://" + self.png("i.png")}
        self.assertIsNone(a.icon(app, 14))  # not yet: queued
        self.wait(a)
        img = a.icon(app, 14)
        self.assertEqual(img.size, (14, 14))
        self.assertEqual(len(os.listdir(os.path.join(config.CACHE_DIR, "art"))), 1)

    def test_installed_app_uses_launcher_icon_without_network(self):
        base = art.APPLAUNCH
        os.makedirs(base + "/applications")
        os.makedirs(base + "/share/images")
        Image.new("RGBA", (48, 48), (0, 255, 0, 255)).save(base + "/share/images/y.png")
        with open(base + "/applications/y.desktop", "w") as f:
            f.write("[Desktop Entry]\nIcon=share/images/y.png\n")
        a = art.Art()
        app = {"package": "y", "installed": "1.0", "icon_url": "file:///nonexistent.png"}
        img = a.icon(app, 24)
        self.assertEqual(img.getpixel((12, 12))[:3], (0, 255, 0))
        self.assertFalse(a.busy())  # nothing downloaded

    def test_broken_url_and_non_image_fail_quietly(self):
        a = art.Art()
        bad = os.path.join(self.d, "not-image.png")
        with open(bad, "w") as f:
            f.write("<html>404</html>")
        for url in ("file:///does/not/exist.png", "file://" + bad):
            app = {"package": url, "installed": None, "icon_url": url}
            a.icon(app, 14)
            self.wait(a)
            self.assertIsNone(a.icon(app, 14))
        self.assertFalse(os.path.exists(os.path.join(config.CACHE_DIR, "art",
                                                     "x.png")))

    def test_screenshot_states_and_toggle(self):
        a = art.Art()
        url = "file://" + self.png("s.png", (320, 170))
        self.assertEqual(a.screenshot(url)[1], "loading")
        self.wait(a)
        img, state = a.screenshot(url)
        self.assertEqual((state, img.size), ("ok", (320, 170)))
        art.set_enabled(False)
        self.assertEqual(art.Art().screenshot(url)[1], "off")
        art.set_enabled(True)
        self.assertTrue(art.enabled())

    def test_registry_art_fields(self):
        apps = store.normalise({"apps": [{
            "title": "T", "version": "1", "download": {"package": "t"},
            "icon": "https://x/pool/main/t/icon.png",
            "screenshots": ["https://x/s1.png", "relative.png", "https://x/s2.png"]}]})
        self.assertEqual(apps[0]["icon_url"], "https://x/pool/main/t/icon.png")
        self.assertEqual(apps[0]["screenshots"], ["https://x/s1.png", "https://x/s2.png"])


if __name__ == "__main__":
    unittest.main()
