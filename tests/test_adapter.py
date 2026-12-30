import base64
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import tarfile

import adapter


HASH = hashlib.sha512(b"test release").digest()
B64 = base64.b64encode(HASH).decode()
VERSION = "5.133.2"
FILENAME = f"Yandex_Music_amd64_{VERSION}.deb"


def fixture_asar(path, method=None):
    if method is None:
        method = (b"class DebUpdater {\n    doInstall(options) {\n"
                  b'        const cmd = ["dpkg", "-i", installerPath, "||", "apt-get", "install", "-f", "-y"];\n'
                  + b" " * 800 + b"\n    }\n}\n")
    files = {"package.json": json.dumps({"version": VERSION}).encode(),
             "node_modules/electron-updater/out/DebUpdater.js": method}
    header = {"files": {}}
    offset = 0
    for name, payload in files.items():
        h = header
        parts = name.split("/")
        for part in parts[:-1]:
            h = h["files"].setdefault(part, {"files": {}})
        checksum = hashlib.sha256(payload).hexdigest()
        h["files"][parts[-1]] = {
            "size": len(payload), "offset": str(offset),
            "integrity": {"algorithm": "SHA256", "hash": checksum,
                          "blockSize": 4194304, "blocks": [checksum]},
        }
        offset += len(payload)
    raw = json.dumps(header, separators=(",", ":")).encode()
    pad = (-len(raw)) % 4
    b = len(raw) + pad + 8
    path.write_bytes(struct.pack("<4I", 4, b, b - 4, len(raw))
                     + raw + b"\0" * pad + b"".join(files.values()))
    return files


class ManifestTests(unittest.TestCase):
    def test_valid(self):
        raw = f"version: {VERSION}\nfiles:\n  - url: {FILENAME}\n    sha512: {B64}\n"
        self.assertEqual(adapter.parse_manifest(raw), (VERSION, FILENAME, HASH))

    def test_legacy_manifest(self):
        raw = f"version: {VERSION}\npath: {FILENAME}\nsha512: {B64}\n"
        self.assertEqual(adapter.parse_manifest(raw), (VERSION, FILENAME, HASH))

    def test_reject_invalid_checksum(self):
        with self.assertRaises((ValueError, TypeError)):
            adapter.parse_manifest(f"version: {VERSION}\npath: {FILENAME}\nsha512: SKIP")

    def test_reject_arbitrary_path(self):
        with self.assertRaises(ValueError):
            adapter.parse_manifest(f"version: {VERSION}\npath: ../../../bad.deb\nsha512: {B64}")

    def test_untrusted_url(self):
        for url in ("http://desktop.app.music.yandex.net/stable/a",
                    "https://example.com/stable/a",
                    "https://desktop.app.music.yandex.net/stable/%2e%2e/a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                adapter.check_url(url)

    def test_release(self):
        self.assertEqual(adapter.package_release(VERSION, None), "1")
        self.assertEqual(adapter.package_release(VERSION, VERSION + "-2"), "3")
        with patch("adapter.output", return_value="-1"):
            with self.assertRaises(ValueError):
                adapter.package_release(VERSION, "6.0.0-1")


class AsarTests(unittest.TestCase):
    def test_patch_preserves_size_and_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.asar"
            fixture_asar(p)
            size = p.stat().st_size
            adapter.patch_asar(p, VERSION)
            self.assertEqual(size, p.stat().st_size)
            with p.open("rb") as f:
                _, b, _, d = struct.unpack("<4I", f.read(16))
                h = json.loads(f.read(d))
                e = h
                for item in "node_modules/electron-updater/out/DebUpdater.js".split("/"):
                    e = e["files"][item]
                f.seek(8+b+int(e["offset"]))
                raw = f.read(e["size"])
                self.assertIn(adapter.HELPER.encode(), raw)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), e["integrity"]["hash"])

    def test_unsupported_method_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.asar"
            fixture_asar(p, b"class DebUpdater {\n    doInstall(options) {\n        return true;\n    }\n}\n")
            before = p.read_bytes()
            with self.assertRaises(ValueError):
                adapter.patch_asar(p, VERSION)
            self.assertEqual(before, p.read_bytes())

    def test_wrong_version_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.asar"
            fixture_asar(p)
            before = p.read_bytes()
            with self.assertRaises(ValueError):
                adapter.patch_asar(p, "1.0.0")
            self.assertEqual(before, p.read_bytes())


class PackageTests(unittest.TestCase):
    def test_bad_checksum_rejected_before_unpack(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / FILENAME
            p.write_bytes(b"corrupted")
            with patch("adapter.extract_deb") as extract:
                with self.assertRaises(ValueError):
                    adapter.build_package(p, Path(tmp), VERSION, HASH)
                extract.assert_not_called()


if __name__ == "__main__":
    unittest.main()
