"""Extract the code payload from the exact APK, retaining the release asset names."""
from __future__ import annotations

import argparse
import json
import shutil
import tomllib
import zipfile
from io import BytesIO
from pathlib import Path


def package_assets(apk_dir: Path, output: Path) -> tuple[Path, Path]:
    apks = sorted(apk_dir.glob("*.apk"))
    if len(apks) != 1:
        raise ValueError(f"Ожидался один APK в {apk_dir}, найдено {len(apks)}")
    with zipfile.ZipFile(apks[0]) as apk:
        data = apk.read("assets/app.zip")
        names = apk.namelist()
        if not any(n.startswith("lib/arm64-v8a/") for n in names):
            raise ValueError("В APK отсутствуют библиотеки arm64-v8a")
    with zipfile.ZipFile(BytesIO(data)) as code:
        required = {"main.pyc", "takt/ui/app.pyc", "takt/native_stamp.json"}
        if not required <= set(code.namelist()):
            raise ValueError("В APK отсутствует ожидаемый код приложения")
        stamp = json.loads(code.read("takt/native_stamp.json"))
        if not stamp.get("native") or not stamp.get("version"):
            raise ValueError("Отсутствует отпечаток нативной сборки")
        version = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        if stamp["version"] != version:
            raise ValueError("Версия APK не совпадает с версией проекта")
    output.mkdir(parents=True, exist_ok=True)
    target_apk, target_code = output / "Takt-Android.apk", output / "Takt-Code.zip"
    shutil.copy2(apks[0], target_apk)
    target_code.write_bytes(data)
    return target_apk, target_code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk-dir", type=Path, default=Path("build/apk"))
    parser.add_argument("--output", type=Path, default=Path("release"))
    args = parser.parse_args()
    for path in package_assets(args.apk_dir, args.output):
        print(path, path.stat().st_size)
