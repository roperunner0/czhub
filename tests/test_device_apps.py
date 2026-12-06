"""Apps on the device that the store doesn't know about.

The bug these cover: czhub built its app list from the store registry plus its
own install records, so an app that came with the device or was installed by
hand was checked by nothing at all - not czhub, and not apt, which has no
source for any of them.
"""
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
     "download": {"package": "dualradio"}}]}
RELS = {"RIAL0/DualRadio": {"tag_name": "v1.5.0", "assets": []},
        "m5stack/compass": {"tag_name": "v9.0.0", "assets": []},
        "roperunner0/czhub": {"tag_name": "v0.8.0", "assets": []}}
# dualradio is in the store; the rest are not.
INSTALLED = {"dualradio": "1.4.0", "m5cardputerzero-compass": "0.2.4",
             "czhub": "0.7.0", "localsend": "0.2.0-rev1"}
# What the launcher shows: the store app, three packaged non-store apps, and
# one app that no package owns (copied onto the device by hand).
LAUNCHER = {
    "dualradio": {"package": "dualradio", "title": "DualRadio"},
    "m5cardputerzero-compass": {"package": "m5cardputerzero-compass", "title": "Compass"},
    "czhub": {"package": "czhub", "title": "czhub"},
    "localsend": {"package": "localsend", "title": "LocalSend"},
    "signalfox": {"package": None, "title": "SignalFox"},
}


class DeviceAppsBase(unittest.TestCase):
    homepages = {}
    overrides = {}

    def setUp(self):
        self.d = tempfile.mkdtemp()
        reg = os.path.join(self.d, "reg.json")
        with open(reg, "w") as f:
            json.dump(REG, f)
        cfg = os.path.join(self.d, "config.json")
        with open(cfg, "w") as f:
            json.dump({"repo_overrides": self.overrides}, f)
        self.calls = []

        def latest(o, r):
            self.calls.append(f"{o}/{r}")
            return RELS[f"{o}/{r}"]

        self.patches = [
            mock.patch.object(config, "CACHE_DIR", os.path.join(self.d, "cache")),
            mock.patch.object(config, "CONFIG_DIR", os.path.join(self.d, "cfg")),
            mock.patch.object(config, "CONFIG_FILE", cfg),
            mock.patch.object(service, "SYSTEM_REPORT",
                              os.path.join(self.d, "system", "updates.json")),
            mock.patch.object(service, "installed_all", return_value=dict(INSTALLED)),
            mock.patch.object(installer, "launcher_apps",
                              return_value={k: dict(v) for k, v in LAUNCHER.items()}),
            mock.patch.object(installer, "deb_homepages", return_value=dict(self.homepages)),
            mock.patch.object(installer, "_user_config_dirs",
                              side_effect=lambda: [os.path.join(self.d, "cfg")]),
            mock.patch("czhub.github.GitHub.latest_release", side_effect=latest),
            mock.patch("czhub.github.GitHub.file_exists", return_value=False),
            mock.patch.dict(os.environ, {"CZHUB_REGISTRY_URL": reg}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def hub(self):
        h = service.Hub()
        h.load_apps(force=True)
        return h

    def app(self, hub, package):
        return next(a for a in hub.apps if a["package"] == package)


class TestEveryAppIsListed(DeviceAppsBase):
    def test_non_store_apps_are_in_the_list(self):
        names = {a["package"] for a in self.hub().apps}
        self.assertEqual(names, set(LAUNCHER))

    def test_they_count_as_present_and_get_checked(self):
        h = self.hub()
        checked = [a["title"] for a in h.apps if a.get("present")]
        self.assertEqual(len(checked), 5)
        h.check_installed(force=True)
        # Every app on the launcher went through the check, not just the store one.
        self.assertEqual(len(h.check_errors), 0)

    def test_store_app_still_reports_its_update(self):
        h = self.hub()
        ups = h.check_installed(force=True)
        self.assertEqual([a["package"] for a in ups], ["dualradio"])

    def test_unlinked_apps_cost_no_api_calls(self):
        h = self.hub()
        h.check_installed(force=True)
        # Only the one app with a repo was asked about.
        self.assertEqual(self.calls, ["RIAL0/DualRadio"])

    def test_packaged_non_store_app_shows_its_version_and_no_repo(self):
        h = self.hub()
        a = self.app(h, "m5cardputerzero-compass")
        self.assertEqual(a["installed"], "0.2.4")
        self.assertFalse(a["store"])
        self.assertIsNone(a["source"])
        self.assertEqual(h.status(a), service.NO_REPO)

    def test_app_with_no_package_has_no_version(self):
        h = self.hub()
        a = self.app(h, "signalfox")
        self.assertTrue(a["present"])
        self.assertIsNone(a["installed"])
        self.assertEqual(a["title"], "SignalFox")

    def test_launcher_title_is_used(self):
        self.assertEqual(self.app(self.hub(), "localsend")["title"], "LocalSend")

    def test_report_still_only_lists_real_updates(self):
        h = self.hub()
        h.check_installed(force=True)
        report = h.write_report()
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["updates"][0]["package"], "dualradio")


class TestOfflineIsStillDetected(DeviceAppsBase):
    """Apps with no repo are skipped without touching the network. They must not
    count towards the "every app failed" test, or a device full of unlinked apps
    would report "all up to date" while offline."""

    def test_offline_raises_even_though_most_apps_need_no_network(self):
        h = self.hub()
        boom = OSError("urlopen error [Errno -3] Temporary failure in name resolution")
        with mock.patch("czhub.github.GitHub.latest_release", side_effect=boom):
            with self.assertRaises(OSError):
                h.check_installed(force=True)
        self.assertEqual([t for t, _ in h.check_errors], ["DualRadio"])

    def test_no_linked_apps_at_all_does_not_raise(self):
        """Nothing was tried, so nothing failed: that isn't an offline error."""
        h = self.hub()
        for a in h.apps:
            a["source"], a["publisher"] = None, None
        self.assertEqual(h.check_installed(force=True), [])
        self.assertEqual(h.check_errors, [])


class TestRepoOverride(DeviceAppsBase):
    overrides = {"m5cardputerzero-compass": "m5stack/compass"}

    def test_override_links_a_non_store_app_and_it_gets_checked(self):
        h = self.hub()
        a = self.app(h, "m5cardputerzero-compass")
        self.assertEqual(a["source"], ["m5stack", "compass"])
        self.assertEqual(a["matched_by"], "manual")
        ups = h.check_installed(force=True)
        self.assertIn("m5stack/compass", self.calls)
        self.assertIn("m5cardputerzero-compass", [u["package"] for u in ups])
        self.assertEqual(h.status(a), service.UPDATE)


class TestHomepageLink(DeviceAppsBase):
    homepages = {"czhub": "https://github.com/roperunner0/czhub",
                 "localsend": "https://www.m5stack.com"}

    def test_github_homepage_links_the_app(self):
        h = self.hub()
        a = self.app(h, "czhub")
        self.assertEqual(a["source"], ["roperunner0", "czhub"])
        self.assertEqual(a["matched_by"], "homepage")
        h.check_installed(force=True)
        self.assertEqual(h.status(a), service.UPDATE)

    def test_non_github_homepage_is_ignored(self):
        a = self.app(self.hub(), "localsend")
        self.assertIsNone(a["source"])

    def test_app_with_a_repo_but_no_version_cannot_be_compared(self):
        """A hand-copied app can be linked to a repo, but there is no installed
        version to compare it against, so it must never be called an update."""
        h = self.hub()
        a = self.app(h, "signalfox")
        a["source"], a["matched_by"] = ["roperunner0", "czhub"], "manual"
        h.check_installed(force=True)
        self.assertEqual(h.status(a), service.NO_VERSION)
        self.assertNotIn(a, h.updates())


class TestLauncherDiscovery(unittest.TestCase):
    """installer.launcher_apps() against a fake /usr/share/APPLaunch."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "apps", "packaged"))
        os.makedirs(os.path.join(self.d, "apps", "byhand"))
        os.makedirs(os.path.join(self.d, "applications"))
        for name, text in (("packaged.desktop", "[Desktop Entry]\nName=Packaged App\n"),
                           ("byhand.desktop", "[Desktop Entry]\nName=By Hand\n"),
                           ("elsewhere.desktop", "[Desktop Entry]\nName=Elsewhere\n"),
                           ("notes.desktop.temple", "[Desktop Entry]\nName=Skip me\n")):
            with open(os.path.join(self.d, "applications", name), "w") as f:
                f.write(text)
        self.p = mock.patch.object(installer, "APP_PREFIX", self.d)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def test_groups_by_package_and_keeps_unowned_apps(self):
        owned = {os.path.join(self.d, "apps", "packaged"): "packaged-pkg",
                 os.path.join(self.d, "applications", "packaged.desktop"): "packaged-pkg",
                 os.path.join(self.d, "applications", "elsewhere.desktop"): "launcher"}
        with mock.patch.object(installer, "_owners", return_value=owned):
            apps = installer.launcher_apps()
        self.assertEqual(set(apps), {"packaged-pkg", "launcher", "byhand"})
        self.assertEqual(apps["packaged-pkg"], {"package": "packaged-pkg",
                                                "title": "Packaged App"})
        self.assertEqual(apps["byhand"], {"package": None, "title": "By Hand"})
        # "launcher" owns an entry named after something else it ships, so that
        # entry's name is not this package's title.
        self.assertEqual(apps["launcher"], {"package": "launcher", "title": None})

    def test_title_fits_rules(self):
        fits = installer._title_fits
        self.assertTrue(fits("m5cardputerzero-compass", "compass", "Compass"))
        self.assertTrue(fits("packaged-pkg", "packaged", "Packaged App"))
        self.assertTrue(fits("czhub", "czhub", "czhub"))
        self.assertTrue(fits("localsend", "lsend_app", "LocalSend"))   # name matches
        self.assertTrue(fits(None, "signalfox", "SignalFox"))          # no package
        self.assertFalse(fits("applaunch", "zclaw", "ZClaw"))          # unrelated
        self.assertFalse(fits("anything", "anything", None))           # no Name=

    def test_non_desktop_files_are_ignored(self):
        with mock.patch.object(installer, "_owners", return_value={}):
            self.assertNotIn("notes.desktop", installer.launcher_apps())
            self.assertNotIn("notes", installer.launcher_apps())

    def test_owners_parses_dpkg_output(self):
        want = ["/a/one", "/a/two", "/a/three"]
        out = ("pkg-one: /a/one\n"
               "div-a, div-b: /a/two\n"
               "dpkg-query: no path found matching pattern /a/three\n"
               "other: /not/asked/for\n")
        with mock.patch.object(installer.shutil, "which", return_value="/usr/bin/dpkg"), \
                mock.patch.object(installer.subprocess, "run",
                                  return_value=mock.Mock(stdout=out)):
            self.assertEqual(installer._owners(want),
                             {"/a/one": "pkg-one", "/a/two": "div-a"})


class TestTimerUnit(unittest.TestCase):
    """The timer had only monotonic triggers, so once it elapsed while the
    device was off it was left with no next run and stopped firing."""

    def setUp(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "packaging", "systemd",
                               "czhub-update-check.timer")) as f:
            self.text = f.read()

    def test_has_a_calendar_schedule(self):
        self.assertIn("OnCalendar=", self.text)

    def test_persistent_catches_up_missed_runs(self):
        self.assertIn("Persistent=true", self.text)

    def test_no_bare_onunitactivesec(self):
        live = [l for l in self.text.splitlines() if not l.lstrip().startswith("#")]
        self.assertFalse([l for l in live if "OnUnitActiveSec=" in l])


if __name__ == "__main__":
    unittest.main()
