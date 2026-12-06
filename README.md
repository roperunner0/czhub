# czhub: GitHub companion for the CardputerZero App Store

czhub checks your App Store apps against GitHub. It shows which installed
apps have a newer GitHub release and updates them in one step, installs apps
from any GitHub repo (even ones not in the store), shows the repo behind
every store app, and each app's README and release notes. It has a built-in setup flow and help on every
screen (press **H**).

- Pure Python. Needs only `python3-pil` and `fonts-dejavu-core` (both
  standard on Raspberry Pi OS). Draws to `/dev/fb0` and reads the keyboard
  the same way M5Stack's `Python_FrameBuffer_HelloWorld` example does.
- Reads the official store list at
  `https://cardputerzero.github.io/generated/registry.json`. 82% of store
  apps list a `source_repo`; for the rest, czhub searches the author's
  GitHub account.

## Install on the Cardputer

```bash
sudo apt install ./czhub_0.7.1_all.deb
```

czhub appears in the launcher. The first launch runs setup:

1. **Welcome**: what czhub does.
2. **Connection check**: tests GitHub. On failure it shows the likely cause
   (no Wi-Fi, wrong clock, timeout) and what to do.
3. **Sign in** (optional): shows a code to enter at github.com/login/device
   on your phone. You can skip it.
4. **Done**: opens the main menu.

Run setup again any time: **Help > Run setup again**.

## Installing from GitHub

Open any app and choose **Install / Update / Reinstall from GitHub**, or use
**Main menu > Install from a GitHub repo** for apps that aren't in the store.

| Release contains | What czhub does |
|---|---|
| `.deb` for arm64 or `all` | installs it with `apt-get` (pulls in dependencies), falls back to `dpkg -i` |
| one Linux program for arm64 | wraps it in a `czgh-<owner>-<repo>` .deb with a launcher entry (opens in a terminal) |
| one `.py` script | same, run with `python3` |
| only archives / source | explains why and lists the files |

Safety checks before installing: SHA-256 against GitHub's published digest
(when present), CPU type (.deb `Architecture`, or the program's ELF header),
and a warning if a .deb's package name doesn't match the store app.

The app never uses sudo. Installs, removals and the background-check switch
go through czhub's installer service (`czhub/helper.py`), started by
`czhub-helper.socket` once per request, so nothing runs at idle. It is the
only part of czhub that runs as root, and it trusts nothing the app sends:

- It downloads the release asset from GitHub itself, given only the repo,
  tag and file name, so only a file really published on GitHub installs.
- It installs only APPLaunch apps (a `.desktop` file in
  `/usr/share/APPLaunch/applications`) and never replaces or removes a
  system package (Essential, or Priority required/important).
- A .deb built from source on the device isn't installed by the service.
  czhub shows the `sudo apt install` command to run in the Terminal.

Installs are recorded in `~/.config/czhub/installed.json` (repo, tag, file,
SHA-256). Apps installed this way show up under My installed apps.
**Uninstall** removes the package with `dpkg -r`.

## Building from source

When a release has no installable file but the project uses the CardputerZero
packaging convention (`packaging/meta.env` + `stage.sh`, or
`scripts/packaging/` like RaspyJack), czhub offers **Build / Update to … from
source**:

1. Preflight: checks for `meta.env` at the release tag via the contents API
   (no download). Done automatically for apps with an update.
2. Downloads `codeload.github.com/<owner>/<repo>/tar.gz/refs/tags/<tag>`,
   extracts it safely (no absolute paths, `..` or device files).
3. Runs `build.sh` (optional) and `stage.sh` **as the current user**, with the
   same environment as M5Stack's `pack-deb.sh` (`STAGE`, `APP_INSTALL_DIR`,
   `INSTALL_PREFIX`, `PKG_NAME`, `PKG_VERSION`, `PACKAGING_DIR`).
4. Writes the `.desktop`, `DEBIAN/control` (Version = `<tag>-<PKG_REVISION>`)
   and maintainer scripts, then `dpkg-deb --root-owner-group`.
5. Installs and tracks it (`kind: source`), with the before → after result.

**Older release lines:** if the latest release has no packaging but the
default branch does (RaspyJack: v1.0.7 is the pre-CardputerZero Pi version;
the store's 0.1.4 comes from main), the release is marked `(old)`, isn't
counted as an update, and czhub offers **Build latest code (main branch)**:
it builds the newest commit with version
`<PKG_VERSION>+git<YYYYMMDD>.<sha7>-<PKG_REVISION>`, which sorts above the
store build and below later commits.

Tested by building RaspyJack (v1.0.7 and main) from its real source: same package name,
maintainer, launcher entry and scripts as the store build, and it passes the
store's install-path policy. Compiled C/LVGL projects that expect a PC
toolchain will usually fail; the build log is one key away (L). Code:
`czhub/builder.py` (`def preflight(`, `def build_deb(`, `def install_from_source(`).

## App art

Lists show a 14 px icon per app; app details show a 24 px icon and a
**Screenshots** option (store screenshots are 320×170, so they're shown full
screen; ←/→ to flip, the label fades after 2.5 s).

- Installed apps use their own launcher icon (`/usr/share/APPLaunch/...`), no
  network needed.
- Others use the registry's `icon` / `screenshots` URLs, downloaded on one
  background thread only for what's on screen, verified as images (max 3 MB),
  and cached in `~/.cache/czhub/art/`.
- **Account & settings → App art** turns downloads off (`~/.config/czhub/no_art`).

Code: `czhub/art.py` (`class Art`, `def icon(`, `def screenshot(`),
`class ScreenshotScreen` in `czhub/gui/screens.py`.

## Update checks

A systemd timer (`czhub-update-check.timer`) runs `czhub check-updates
--system` 10 minutes after boot and at 03:00, 09:00, 15:00 and 21:00 (±20 min),
catching up a missed run if the device was off. It checks
every app on the launcher — store apps, apps czhub installed from GitHub (for
all users), the apps that shipped on the device, and anything copied in by hand
— then writes `/var/lib/czhub/updates.json`. **It never installs anything.**

An app is matched to a GitHub repo by its store entry, by a `repo_overrides`
entry in `~/.config/czhub/config.json`, or by the `Homepage:` field of its
installed `.deb`. An app with no repo is still listed, as `no repo`: nothing can
check it, and apt can't either, since these packages come from local `.deb`
files and no apt source offers a newer one. An app with no owning package at all
is listed as `no version`.

- czhub's main menu shows the count, including the last background result
  while a fresh check runs.
- **Updates → Y (Review all)** walks through each update: old → new version,
  file, checksum status and release notes. **Y** updates, **N** = not now,
  **S** = skip this version (stored in `~/.config/czhub/skipped.json`;
  reminders come back when a newer tag is released), **Esc** stops.
- **Account & settings**: Check for updates now, Background checks on/off
  (`systemctl enable/disable --now`), Terminal notice on/off.
- The **Terminal notice** is opt-in per user: it adds a guarded line to
  `~/.bashrc` (the store doesn't allow packages to add `/etc/profile.d`
  files). The line does nothing if czhub is removed.
- Background checks run signed out (60 requests/hour, about one per installed
  app per check).
- The timer is enabled on first install. Upgrades keep your on/off choice.
  `apt purge czhub` removes `/var/lib/czhub`.

## Keys

| Key | Action |
|---|---|
| Arrows (or `;` `.` `,` `/`) | move / page |
| Enter | open |
| Esc / Backspace | back |
| H (or `?`) | help for this screen |
| R | refresh / recheck GitHub |
| S | search the app list |
| Y / N | confirm / cancel (install, uninstall) |
| L | install log (after an install) |
| Tab | switch filter: All / Installed / Updates |
| Q | quit (main menu) |

## Developer setup: enabling sign-in (once)

Sign-in needs a **GitHub App** (not an OAuth App). End users never see this
step; you do it once as the app's developer.

1. GitHub → Settings → Developer settings → **GitHub Apps** → **New GitHub App**.
   Name: `czhub`. Homepage URL: `https://github.com/roperunner0/czhub`.
2. Untick **Webhook → Active**.
3. **Permissions:** leave everything at *No access*.
4. Tick **Enable Device Flow**.
5. Opt out of **user-to-server token expiration** (refreshing needs a client
   secret, which can't be kept secret in a shipped app).
6. Copy the **Client ID**. Don't generate a client secret or private key.
7. Build with it:

```bash
CZHUB_CLIENT_ID=Iv23li... ./build_deb.sh
```

Why a GitHub App: its tokens can only ever have the permissions set on the
app (none here). If someone copies the public Client ID into their own tool,
they can't use it to request more access under czhub's name, which an OAuth
App would allow.

The client ID ends up in `/usr/share/APPLaunch/apps/czhub/client_id` inside
the package. It's public by design but stays out of the source code and git.
Without it, czhub works signed out (60 GitHub checks an hour) and the setup
flow says so.

Users can override it in `~/.config/czhub/config.json`:

```json
{ "client_id": "...", "registry_url": "...", "repo_overrides": {"app": "owner/repo"} }
```

## Terminal commands

```bash
czhub doctor     # network, sign-in and rate-limit check
czhub login      # device-code sign-in
czhub store      # every store app and its repo
czhub check      # installed apps vs latest GitHub release
czhub logout
```

> The launcher may run apps as a different user than your terminal (e.g.
> root). Each user has their own sign-in in `~/.config/czhub/`. If the GUI
> says you're signed out after `czhub login`, sign in from the GUI.

## Development

```bash
python3 -m unittest tests.test_core tests.test_gui tests.test_installer tests.test_updates tests.test_builder tests.test_art  # 62 tests
CZHUB_TEST_INSTALL=1 sudo -E python3 -m unittest tests.test_installer  # + real dpkg install/remove
python3 -m czhub.gui --demo                          # on device, sample data
python3 -m czhub.gui --sim out/ "enter,down,enter"   # render screens to PNG
python3 -m czhub.gui --sim out/ "enter,enter" --setup --signed-out
./build_deb.sh                                       # tests + .deb in dist/
```

`--sim` flags: `--setup`, `--signed-out`, `--no-client-id`, `--offline`.
Store screenshots in `screenshots/` were made with `--sim`.

## Code map (searchable)

| File | Look for |
|---|---|
| `czhub/gui/screens.py` | `class WelcomeScreen`, `class DeviceCodeScreen`, `class HomeScreen`, `class AppListScreen`, `class AppDetailScreen`, `class HelpScreen` |
| `czhub/builder.py` | `def preflight(`, `def build_deb(`, `def install_from_source(` |
| `czhub/installer.py` | `def pick(`, `def download(`, `def check(`, `def wrap(`, `def install_deb(`, `def install_candidate(` |
| `czhub/gui/screens.py` (install) | `class InstallScreen`, `class RemoveScreen`, `class RepoEntryScreen`, `def no_install_reason(` |
| `czhub/service.py` (updates) | `def write_report(`, `def read_report(`, `def skip_version(`, `SYSTEM_REPORT` |
| `czhub/background.py` / `czhub/notice.py` | timer on/off, `~/.bashrc` notice block |
| `czhub/gui/screens.py` (updates) | `class ReviewScreen`, `class AccountScreen`, `class TaskScreen` |
| `packaging/systemd/` | `czhub-update-check.service`, `.timer` |
| `czhub/gui/help.py` | `TOPICS =` (all help text) |
| `czhub/gui/keys.py` | `def translate(`, `CARDPUTER_KBD` |
| `czhub/gui/display.py` | `def to_rgb565(`, `class Framebuffer` |
| `czhub/gui/app.py` | `class App`, `def run(` |
| `czhub/service.py` | `class Hub`, `def status(`, `def net_check(` |
| `czhub/store.py` | `def normalise(` (registry schema v2) |
| `build_deb.sh` | package layout, `CZHUB_CLIENT_ID` |
| `app-builder.json` | store listing for `czdev publish` |

## Publishing to the App Store

`app-builder.json` already passes the store rules (category, 320×170
screenshots, icon, license, share code `CZHB`, permissions). It declares
`network` and `background_service` (the update timer). Push this
folder to `github.com/roperunner0/czhub`, then:

```bash
czdev publish --deb dist/czhub_0.7.1_all.deb
```

A first release needs a short video of the app running on a real device,
posted in the PR.

## Next up

- Archive (.zip/.tar.gz) installs with a "choose what to run" step.
- Optional: let background checks use the sign-in token for higher limits.
