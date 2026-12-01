import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from czhub import auth, config, store  # noqa: E402
from czhub.github import parse_repo  # noqa: E402
from czhub.versions import clean_tag, compare  # noqa: E402

SAMPLE_LIST = [
    {"package": "yubikey-otp", "app_name": "YubiKey OTP", "version": "0.1.3",
     "source": "https://github.com/maxrenke/cardputerzero-yubikey-otp",
     "download": {"url": "https://github.com/maxrenke/packages/releases/download/"
                         "yubikey-otp-0.1.3/yubikey-otp_0.1.3_arm64.deb"}},
    {"name": "zerozest", "version": "0.1.0",
     "download": {"url": "https://github.com/somedev/packages/releases/download/x/z.deb"}},
    {"package": "nested", "version": "2.0",
     "store": {"homepage": "https://github.com/a/b.git"}},
]


class TestParsing(unittest.TestCase):
    def test_parse_repo(self):
        self.assertEqual(parse_repo("https://github.com/o/r"), ("o", "r"))
        self.assertEqual(parse_repo("git@github.com:o/r.git"), ("o", "r"))
        self.assertEqual(parse_repo("https://github.com/o/r/tree/main"), ("o", "r"))
        self.assertIsNone(parse_repo("https://gitlab.com/o/r"))

    def test_normalise_list(self):
        apps = {a["package"]: a for a in store.normalise(SAMPLE_LIST)}
        self.assertEqual(apps["yubikey-otp"]["source"],
                         ("maxrenke", "cardputerzero-yubikey-otp"))
        self.assertEqual(apps["yubikey-otp"]["publisher"], "maxrenke")
        self.assertIsNone(apps["zerozest"]["source"])
        self.assertEqual(apps["zerozest"]["publisher"], "somedev")
        self.assertEqual(apps["nested"]["source"], ("a", "b"))

    def test_normalise_wrapped_and_keyed(self):
        self.assertEqual(len(store.normalise({"packages": SAMPLE_LIST})), 3)
        keyed = {"foo": {"version": "1"}, "bar": {"version": "2"}}
        self.assertEqual({a["package"] for a in store.normalise(keyed)}, {"foo", "bar"})

    def test_packages_fork_not_treated_as_source(self):
        e = [{"package": "x", "url": "https://github.com/dev/packages/releases/download/a/x.deb"}]
        a = store.normalise(e)[0]
        self.assertIsNone(a["source"])
        self.assertEqual(a["publisher"], "dev")


class TestVersions(unittest.TestCase):
    def test_clean_tag(self):
        self.assertEqual(clean_tag("v1.2.3"), "1.2.3")
        self.assertEqual(clean_tag("release-0.4"), "0.4")

    def test_compare(self):
        self.assertEqual(compare("1.10", "1.9"), 1)
        self.assertEqual(compare("0.1.3", "0.1.3"), 0)
        self.assertEqual(compare("1.0~rc1", "1.0"), -1)

    def test_compare_fallback(self):
        with mock.patch("czhub.versions.shutil.which", return_value=None):
            self.assertEqual(compare("1.10", "1.9"), 1)
            self.assertEqual(compare("1.2", "1.3"), -1)


class TestNewer(unittest.TestCase):
    def test_tag_with_and_without_debian_revision(self):
        from czhub.versions import newer
        self.assertFalse(newer("0.1.0-1", "0.1.0-1"))       # Radio Field Kit Zero case
        self.assertFalse(newer("1.0.0", "1.0.0-m5stack1"))  # tag without revision
        self.assertFalse(newer("1.0.0", "1:1.0.0-1"))       # epoch
        self.assertTrue(newer("1.5.0", "1.4.0-1"))
        self.assertTrue(newer("0.1.0-2", "0.1.0-1"))        # new Debian revision
        self.assertTrue(newer("1.0.7", "0.1.4-raspyjack1"))
        self.assertFalse(newer("0.6.1", "1.2.0"))


class TestAuth(unittest.TestCase):
    def test_poll_handles_pending_and_slow_down(self):
        responses = iter([{"error": "authorization_pending"},
                          {"error": "slow_down", "interval": 10},
                          {"access_token": "tok123"}])
        sleeps = []
        with mock.patch("czhub.auth.request_json", side_effect=lambda *a, **k: next(responses)):
            tok = auth.poll("cid", "dc", interval=5, sleep=sleeps.append)
        self.assertEqual(tok, "tok123")
        self.assertEqual(sleeps, [5, 5, 10])

    def test_poll_denied(self):
        with mock.patch("czhub.auth.request_json", return_value={"error": "access_denied"}):
            with self.assertRaises(auth.AuthError):
                auth.poll("cid", "dc", sleep=lambda s: None)

    def test_start_requires_client_id(self):
        with self.assertRaises(auth.AuthError):
            auth.start(None)


class TestToken(unittest.TestCase):
    def test_token_file_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(config, "CONFIG_DIR", d), \
                 mock.patch.object(config, "TOKEN_FILE", os.path.join(d, "token")):
                config.save_token("abc")
                self.assertEqual(config.load_token(), "abc")
                self.assertEqual(os.stat(config.TOKEN_FILE).st_mode & 0o777, 0o600)
                self.assertTrue(config.delete_token())
                self.assertIsNone(config.load_token())


if __name__ == "__main__":
    unittest.main()


class TestResolveCaching(unittest.TestCase):
    def test_network_error_not_cached_as_no_repo(self):
        from czhub import service
        from czhub.http import HTTPError
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(config, "CACHE_DIR", d), \
             mock.patch.object(config, "CONFIG_FILE", os.path.join(d, "none.json")):
            hub = service.Hub()
            app = {"package": "xapp", "source": None, "publisher": "dev"}
            with mock.patch.object(hub.gh, "_get", side_effect=HTTPError(403, "rate limit")):
                with self.assertRaises(HTTPError):
                    hub.resolve(app)
            self.assertNotIn("xapp", hub.guesses)
            with mock.patch.object(hub.gh, "_get", return_value=[{"name": "x-app"}]):
                self.assertEqual(hub.resolve(app), ["dev", "x-app"])
