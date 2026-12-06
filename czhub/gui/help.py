"""Help topics. Each screen names a topic; pressing H opens it first."""

TOPICS = {
    "start": ("Getting started", """\
czhub connects your CardputerZero to GitHub, where most App Store apps are made.

What it does:
• Shows which of your apps have a newer version on GitHub than you have.
• Lets you read an app's README and release notes.
• Shows the GitHub repo behind each store app.

Getting connected takes three steps:
1. Wi-Fi: connect from Settings on the home screen.
2. Sign in to GitHub (optional, but recommended). You'll get a short code to enter on your phone.
3. That's it. Open Updates to see what's new.

You can run setup again any time from Help > Run setup again."""),

    "keys": ("Keys", """\
Arrows: move. If your arrows need Fn, the keys ; . , / work as up, down, left and right too.
Enter: open or choose.
Esc or Backspace: go back.
H: help for the screen you're on.
R: refresh (check GitHub again).
S: search the app list. Type to filter, Enter or Esc when done.
Symbols while typing: use Sym, e.g. Sym+N for / in owner/repo.
Tab: switch list filter (All / Installed / Updates).
Left / Right: page up and down in long text.
Q: quit (from the main menu)."""),

    "wifi": ("Wi-Fi & connection problems", """\
czhub needs internet to talk to GitHub.

1. Connect to Wi-Fi: go back to the home screen, open Settings > Wi-Fi, and pick your network.
2. "Secure connection failed" usually means the clock is wrong. Check the date and time in Settings.
3. Hotel or café Wi-Fi with a login page won't work until you've logged in on that page from another device. Use your phone's hotspot instead.
4. Weak signal: move closer to the router.

Still stuck? Open the Terminal and run:
  czhub doctor
It tests the network, sign-in and your GitHub limits."""),

    "signin": ("Signing in to GitHub", """\
Do I need to sign in?
No, everything works without it. But GitHub only allows 60 checks an hour when you're signed out, and 5,000 when you're signed in. Checking all your apps can use up 60 fast.

No GitHub account? Making one is free at github.com/signup (do it on your phone).

How it works:
1. Choose Sign in. czhub shows a short code like ABCD-1234.
2. On your phone or computer, go to github.com/login/device
3. Type the code and tap Authorize.
4. czhub signs in by itself within a few seconds.

Your phone doesn't need to be on the same Wi-Fi. Codes expire after 15 minutes; just get a new one.

Safety: only enter a code your own Cardputer is showing you, right after you chose Sign in. Never enter a code someone sends you.

czhub asks for no extra permissions. It reads public info only and can't change anything on your account."""),

    "install": ("Installing from GitHub", """\
czhub can install an app straight from its GitHub release, including apps that aren't in the App Store (Main menu > Install from a GitHub repo).

What it can install:
• a .deb package for this device (arm64 or "all")
• a single Linux program for arm64
• a single Python script (.py)
Programs and scripts are added to the launcher for you and open in a terminal window. Zip and tar files, and source-only releases, can't be installed automatically.

Safety checks, before anything is installed:
• the download must match GitHub's checksum (when GitHub has one)
• it must be built for this device's CPU
• if a package's name doesn't match the store app, you're warned first

Apps from GitHub aren't reviewed by the App Store. Only install from developers you trust.

Admin rights: installing needs root, so czhub's own installer service does it. The app itself never gets admin rights. The service downloads the release from GitHub itself and checks it again, so only real GitHub releases install. It installs only apps (packages with a launcher entry) and never replaces a system package.

Uninstall: open the app in czhub and choose Uninstall. Updates: when GitHub has a newer release, the app shows UPDATE and the Update option."""),

    "build": ("Building from source", """\
Some releases have no ready-made .deb file, often because the developer hasn't attached one yet, or it's still waiting for App Store approval. If the project uses the standard CardputerZero packaging files (packaging/meta.env and stage.sh), czhub can build the .deb right on your Cardputer.

What happens:
1. czhub downloads the source code for that exact release.
2. It runs the developer's build.sh (if any) and stage.sh. These run as you, not as admin.
3. It packs the .deb the same way M5Stack's own packaging script does, using the release's version number.
4. It doesn't install it. czhub's installer service only installs releases it downloads from GitHub, never a file built on the device. czhub shows the command to install the build by hand in the Terminal (sudo apt install ...).

Good to know:
• Source code downloads have no GitHub checksum. czhub fetches the exact release tag over a secure connection.
• Installing runs the package's own install scripts as admin, the same as any .deb from the App Store.
• Python apps build in seconds. Apps that need compiling (C/C++) usually expect a PC toolchain and may fail. If so, czhub shows the build log (L).
• Big repos can be large downloads (RaspyJack's source is about 180 MB).
• The built file is kept in ~/.cache/czhub/downloads.

Build latest code (main branch):
Some apps were ported to the CardputerZero after their last GitHub release (RaspyJack is one). Their latest release is the older, original version, so czhub doesn't count it as an update. Instead it offers to build the newest commit. Its version looks like 0.1.4+git20261127.f07d36f, which sorts above the App Store's 0.1.4. It's not an official release, so it may be less tested."""),

    "updates": ("Update checks & reviewing updates", """\
czhub checks every app on your launcher against GitHub four times a day in the background, even when czhub isn't open.

When updates are found:
• czhub's main menu shows how many.
• If you turn on Terminal notice (Account & settings), opening the Terminal shows a one-line notice.

To install them: Main menu > Updates, then press Y to review all. For each app you'll see the old and new version, the file, and the release notes:
• Y: update now
• N: not now (you'll be reminded next time)
• S: skip this version (no reminders until a newer one comes out)
• Esc: stop reviewing
Nothing is ever installed without you pressing Y.

Turn background checks on or off, or check right away, in Account & settings. In the Terminal:
  czhub check-updates   (check now)
  czhub updates         (show the last result)
  czhub notice on       (Terminal notice for this user)

Background checks don't use your GitHub sign-in, so they count toward the signed-out limit of 60 an hour. One check uses about one request per installed app."""),

    "statuses": ("What the labels mean", """\
UPDATE: you have this app installed, and GitHub has a newer release.
NEWER: not installed; GitHub has a newer release than the App Store.
✓: up to date.
skipped: GitHub has a newer version, but you chose to skip it.
✓ with "(old)" on GitHub: the latest GitHub release is from before the app was ported to the CardputerZero, so it isn't an update even if its number is bigger. You can build the latest code instead.
no repo: the developer didn't list a GitHub repo, and czhub couldn't find one. Apps that came with the device usually have none.
no version: the app is on your launcher but no package owns it, so there's no version number to compare. Someone copied it onto the device by hand.
no release: the repo exists but has no releases to compare.
(guess): czhub found the repo by searching the developer's account. It's usually right, but check the README.
Blank: not checked yet. Open the app or press R."""),

    "norepo": ("Why does an app have no repo?", """\
App Store apps can list their source code repo, but it's optional. About 1 in 5 apps don't.

When that happens, czhub looks through the developer's GitHub account for a repo with the same name as the app, and marks what it finds as (guess).

Apps that aren't in the store at all — the ones that came on the device, and anything installed by hand — are listed too, under Installed. Most have no repo to check, and apt has no source for them either, so nothing can tell you when they change.

You can link any app yourself. In the Terminal, edit ~/.config/czhub/config.json and add:
  "repo_overrides": {"app-name": "owner/repo"}

Use the name czhub shows under the title. czhub also reads the Homepage: field of an installed .deb, so an app that points at its own GitHub repo is linked for you."""),

    "privacy": ("Your account & data", """\
When you sign in, czhub saves a sign-in token on this device at ~/.config/czhub/token. Only your user can read it.

czhub asks for no extra permissions: it can read public info and nothing else. It can't post, delete or change anything on your GitHub account.

To sign out, open Account > Sign out. That deletes the token from this device.

To cut off access completely, go to github.com/settings/applications on any device and revoke czhub."""),

    "dev": ("For developers", """\
Sign-in uses a GitHub App with Device Flow enabled, no permissions, and token expiration turned off. The app's Client ID is shipped in the package at /usr/share/APPLaunch/apps/czhub/client_id. You can override it in ~/.config/czhub/config.json ("client_id") or with the CZHUB_CLIENT_ID environment variable.

No client secret is used or needed.

Command line: czhub login | whoami | doctor | store | check
Store list: cardputerzero.github.io/generated/registry.json"""),
}

ORDER = ["start", "keys", "wifi", "signin", "install", "build", "updates", "statuses", "norepo", "privacy", "dev"]
