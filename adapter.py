#!/usr/bin/python
"""Unofficial Arch Linux packaging adapter for the official Yandex Music client."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

import yaml

NAME = "yandexmusic"
HELPER = "/usr/lib/yandexmusic-arch/update"
FEED = "https://desktop.app.music.yandex.net/stable/"
HOSTS = {"desktop.app.music.yandex.net", "music-desktop-application.s3.yandex.net"}
APP = Path("opt/Яндекс Музыка")
DEPS = ("gtk3", "libnotify", "nss", "libxss", "libxtst", "xdg-utils",
        "at-spi2-core", "util-linux-libs", "libsecret", "alsa-lib",
        "python", "python-yaml", "base-devel", "polkit")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def installed_version():
    result = subprocess.run(["/usr/bin/pacman", "-Q", NAME], text=True,
                            capture_output=True)
    return result.stdout.split()[1] if result.returncode == 0 else None


def check_url(url):
    u = urllib.parse.urlsplit(url)
    require(u.scheme == "https" and u.hostname in HOSTS and u.port in (None, 443)
            and not u.username and not u.password and not u.query and not u.fragment
            and u.path.startswith("/stable/"), "Unexpected update URL")
    require(".." not in PurePosixPath(urllib.parse.unquote(u.path)).parts,
            "Unexpected update URL path")


class VendorRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url):
    check_url(url)
    opener = urllib.request.build_opener(VendorRedirect())
    response = opener.open(url, timeout=30)
    check_url(response.geturl())
    return response


def decode_checksum(value):
    require(isinstance(value, str), "Missing SHA-512")
    raw = base64.b64decode("".join(value.split()), validate=True)
    require(len(raw) == 64, "Invalid SHA-512")
    return raw


def parse_manifest(raw):
    doc = yaml.safe_load(raw)
    require(isinstance(doc, dict), "Invalid release manifest")
    version = doc.get("version")
    require(isinstance(version, str) and VERSION.fullmatch(version), "Unsupported version")
    filename = f"Yandex_Music_amd64_{version}.deb"
    for entry in doc.get("files", []):
        if isinstance(entry, dict) and entry.get("url") == filename:
            checksum = decode_checksum(entry.get("sha512"))
            break
    else:
        require(doc.get("path") == filename, "No supported Debian package in manifest")
        checksum = decode_checksum(doc.get("sha512"))
    return version, filename, checksum


def manifest():
    with request(FEED + "latest-linux.yml") as response:
        raw = response.read(1024 * 1024 + 1)
    require(len(raw) <= 1024 * 1024, "Release manifest too large")
    return parse_manifest(raw)


def digest(path, algorithm):
    with path.open("rb") as f:
        return hashlib.file_digest(f, algorithm).digest()


def verified_download(path, filename, checksum):
    with request(FEED + filename) as response, path.open("xb") as f:
        shutil.copyfileobj(response, f)
    require(digest(path, "sha512") == checksum, "Downloaded file SHA-512 mismatch")


def patch_asar(path, version):
    """Replace only the known Debian installer; preserve all offsets and integrity metadata."""
    with path.open("r+b") as f:
        a, b, _, d = struct.unpack("<4I", f.read(16))
        require(a == 4 and b >= d + 8 and d < 64 * 1024 * 1024, "Unexpected ASAR header")
        raw = f.read(d)
        header = json.loads(raw)
        base = 8 + b

        def entry(name):
            h = header
            for part in name.split("/"):
                h = h["files"][part]
            f.seek(base + int(h["offset"]))
            data = f.read(h["size"])
            require(len(data) == h["size"], "Truncated ASAR")
            require(hashlib.sha256(data).hexdigest() == h["integrity"]["hash"],
                    "ASAR integrity mismatch")
            return h, data

        _, metadata = entry("package.json")
        require(json.loads(metadata)["version"] == version, "Package version mismatch")
        e, old = entry("node_modules/electron-updater/out/DebUpdater.js")
        start = old.index(b"    doInstall(options) {")
        end = old.index(b"\n    }\n}", start) + len(b"\n    }")
        method = old[start:end]
        require(b'"dpkg", "-i"' in method and b'"apt-get", "install"' in method,
                "Unrecognized upstream installer; no changes made")
        new = b"""    doInstall(options) {
        const p = super.installerPath;
        if (!p) return false;
        const r = require("child_process").spawnSync("/usr/lib/yandexmusic-arch/update",[p],{encoding:"utf8",maxBuffer:10485760});
        if (r.error || r.status !== 0) { this.dispatchError(new Error("Arch update failed: "+(r.error || r.stderr || r.status))); return false; }
        if (options.isForceRunAfter) this.app.relaunch();
        return true;
    }"""
        require(len(new) <= end - start, "Unsupported installer length")
        payload = old[:start] + new.ljust(end - start, b" ") + old[end:]
        orig = e["integrity"]["hash"].encode()
        fresh = hashlib.sha256(payload).hexdigest().encode()
        require(raw.count(orig) == 2 and len(e["integrity"]["blocks"]) == 1,
                "Unsupported ASAR integrity layout")
        updated = raw.replace(orig, fresh)
        f.seek(16)
        f.write(updated)
        f.seek(base + int(e["offset"]))
        f.write(payload)


def extract_deb(deb, directory):
    members = output("/usr/bin/ar", "t", str(deb)).splitlines()
    archives = [n for n in members if n in ("data.tar.xz", "data.tar.gz")]
    require(len(archives) == 1, "Unsupported Debian payload")
    archive = directory / archives[0]
    with archive.open("xb") as f:
        run("/usr/bin/ar", "p", str(deb), archives[0], stdout=f)
    payload = directory / "payload"
    payload.mkdir()
    with tarfile.open(archive, "r:*") as t:
        for m in t.getmembers():
            p = PurePosixPath(m.name)
            require(not p.is_absolute() and ".." not in p.parts
                    and (not p.parts or p.parts[0] in ("opt", "usr")),
                    "Unexpected payload entry")
            require(m.isfile() or m.isdir(), "Unsupported link or special file in vendor payload")
        t.extractall(payload, filter="data")
    return payload


def build_package(deb, directory, version, checksum, release="1"):
    require(VERSION.fullmatch(version) is not None, "Invalid version")
    require(re.fullmatch(r"[1-9][0-9]*", release) is not None, "Invalid release")
    require(digest(deb, "sha512") == checksum, "SHA-512 mismatch before extraction")
    payload = extract_deb(deb, directory)
    patch_asar(payload / APP / "resources/app.asar", version)
    (payload / APP / "chrome-sandbox").chmod(0o755)
    bin_dir = payload / "usr/bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / NAME).symlink_to("/opt/Яндекс Музыка/yandexmusic")
    helper = payload / HELPER.lstrip("/")
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__), helper)
    helper.chmod(0o755)
    deps = " ".join(f"'{d}'" for d in DEPS)
    (directory / "PKGBUILD").write_text(f"""pkgname={NAME}
pkgver={version}
pkgrel={release}
pkgdesc='Official Yandex Music Linux client with unofficial Arch update adapter'
arch=('x86_64')
url='https://music.yandex.ru/download/'
license=('custom')
depends=({deps})
conflicts=('yandex-music')
options=('!strip' '!debug' '!lto')
package() {{
  cp -a --no-preserve=ownership "$startdir/payload/." "$pkgdir/"
}}
""")
    env = dict(os.environ, PKGDEST=str(directory), BUILDDIR=str(directory),
               LC_ALL="C.UTF-8")
    run("/usr/bin/makepkg", "--noconfirm", "--clean", "--force", cwd=directory, env=env)
    packages = list(directory.glob("*.pkg.tar.*"))
    require(len(packages) == 1, "Unable to identify built package")
    pkg = packages[0]
    require(output("/usr/bin/pacman", "-Qp", str(pkg)) == f"{NAME} {version}-{release}",
            "Unexpected package identity")
    return pkg


def package_release(version, installed):
    if not installed:
        return "1"
    current, sep, release = installed.rpartition("-")
    require(sep and release.isdecimal(), "Unsupported installed package version")
    if current == version:
        return str(int(release) + 1)
    require(int(output("/usr/bin/vercmp", version, current)) > 0,
            "Refusing to downgrade the installed client")
    return "1"


def cache_source(argument, filename, checksum):
    pending = Path.home() / ".cache/yandexmusic-updater/pending"
    path = Path(argument)
    require(path.is_absolute() and path.parent.resolve() == pending.resolve()
            and path.name == filename and path.resolve() == path,
            "Unexpected cached update path")
    meta = json.loads((pending / "update-info.json").read_text())
    require(meta.get("fileName") == filename and decode_checksum(meta.get("sha512")) == checksum,
            "Downloaded update does not match the official manifest")
    return path


def main():
    if os.geteuid() == 0:
        raise ValueError("Do not run the builder as root")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "build"), nargs="?")
    parser.add_argument("--output", type=Path, help="Destination folder for build-only mode")
    # Electron invokes the installed helper with a single absolute DEB path.
    app_update = len(sys.argv) == 2 and sys.argv[1].startswith("/")
    args = None if app_update else parser.parse_args()
    require(app_update or args.action, "Select install or build")
    if not app_update and args.action == "build":
        require(args.output is not None and args.output.is_dir(), "Provide an existing --output folder")
    version, filename, checksum = manifest()
    current = installed_version()
    if app_update:
        require(current and int(output("/usr/bin/vercmp", version + "-1", current)) > 0,
                "Update is no longer newer than the installed package")
    release = package_release(version, current)
    with tempfile.TemporaryDirectory(prefix="yandexmusic-arch-") as tmp:
        directory = Path(tmp)
        deb = directory / filename
        if app_update:
            shutil.copyfile(cache_source(sys.argv[1], filename, checksum), deb)
        else:
            verified_download(deb, filename, checksum)
        pkg = build_package(deb, directory, version, checksum, release)
        if app_update:
            # No sudoers changes: the desktop's PolicyKit agent asks for authentication.
            run("/usr/bin/pkexec", "--disable-internal-agent", "/usr/bin/pacman",
                "-U", "--noconfirm", str(pkg))
        elif args.action == "install":
            run("/usr/bin/sudo", "/usr/bin/pacman", "-U", str(pkg))
        else:
            target = args.output.resolve() / pkg.name
            with pkg.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            print(target)
            return
        require(installed_version() == f"{version}-{release}", "Installation did not complete")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Yandex Music Arch updater: {exc}", file=sys.stderr)
        sys.exit(1)
