import json
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from takt import __version__
from tools.package_android_assets import package_assets


class AndroidReleaseAssetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.apks = self.root / "apk"
        self.apks.mkdir()

    def apk(self, version=__version__, arm64=True):
        code = BytesIO()
        with zipfile.ZipFile(code, "w") as z:
            z.writestr("main.pyc", b"compiled application entrypoint")
            z.writestr("takt/ui/app.pyc", b"compiled application UI")
            z.writestr("takt/native_stamp.json", json.dumps({"version": version, "native": "a" * 64}))
        with zipfile.ZipFile(self.apks / "app-release.apk", "w") as z:
            z.writestr("assets/app.zip", code.getvalue())
            if arm64:
                z.writestr("lib/arm64-v8a/libflutter.so", b"native runtime")
        return code.getvalue()

    def test_code_asset_is_exact_payload_of_apk(self):
        payload = self.apk()
        apk, code = package_assets(self.apks, self.root / "release")
        self.assertEqual(apk.read_bytes(), (self.apks / "app-release.apk").read_bytes())
        self.assertEqual(code.read_bytes(), payload)

    def test_stale_apk_cannot_be_published_as_new_version(self):
        self.apk(version="0.0.1")
        with self.assertRaises(ValueError):
            package_assets(self.apks, self.root / "release")
        self.assertFalse((self.root / "release").exists())

    def test_apk_without_phone_abi_is_rejected(self):
        self.apk(arm64=False)
        with self.assertRaises(ValueError):
            package_assets(self.apks, self.root / "release")
