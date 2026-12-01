"""Version comparison and installed-package lookup."""
import re
import shutil
import subprocess


def clean_tag(tag):
    """'v1.2.3' / 'release-1.2.3' -> '1.2.3'."""
    if not tag:
        return None
    m = re.search(r"\d+(?:[.\-+~:]\w+)*", tag)
    return m.group(0) if m else tag


def _fallback_key(v):
    parts = re.split(r"[.\-+~:]", v)
    return [(0, int(p)) if p.isdigit() else (1, p) for p in parts]


def _upstream(v):
    """Debian '1.2.0-1' / '1:1.2.0-m5stack1' -> '1.2.0' (GitHub tags carry no revision)."""
    v = v.split(":", 1)[-1]
    return v.rsplit("-", 1)[0] if "-" in v else v


def compare(a, b):
    """-1 if a<b, 0 if equal, 1 if a>b. Uses dpkg rules when available."""
    if a == b:
        return 0
    if shutil.which("dpkg"):
        for op, result in (("lt", -1), ("gt", 1)):
            r = subprocess.run(["dpkg", "--compare-versions", a, op, b],
                               capture_output=True)
            if r.returncode == 0:
                return result
        return 0
    ka, kb = _fallback_key(a), _fallback_key(b)
    return (ka > kb) - (ka < kb)


def newer(github_ver, deb_ver):
    """True if a GitHub release version is newer than a Debian package version."""
    if not github_ver or not deb_ver:
        return False
    # GitHub tags sometimes include the Debian revision ("v0.1.0-1") and
    # sometimes don't ("v1.5.0" for package "1.5.0-1"). Only call it newer if
    # it beats the installed version both with and without the revision.
    return compare(github_ver, deb_ver) > 0 and compare(github_ver, _upstream(deb_ver)) > 0


def installed_all():
    """{package: version} for every installed package (one dpkg-query call)."""
    if not shutil.which("dpkg-query"):
        return {}
    r = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${Status}\t${Version}\n"],
                       capture_output=True, text=True)
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[1].endswith(" installed"):
            out[parts[0]] = parts[2]
    return out


def installed_version(package):
    return installed_all().get(package)
