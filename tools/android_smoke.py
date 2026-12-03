"""Install and launch the release APK on a clean emulator, retaining diagnostics."""
import argparse
import subprocess
import time
from pathlib import Path

PACKAGE = "com.takt.takt"


def adb(*args, check=True):
    return subprocess.run(["adb", *args], check=check, capture_output=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--output", type=Path, default=Path("smoke-results"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    adb("install", "-r", str(args.apk))
    adb("logcat", "-c")
    adb("shell", "am", "start", "-W", "-n", f"{PACKAGE}/.MainActivity")
    # Allow Python extraction and the first Flutter frame on a cold emulator.
    time.sleep(40)
    logs = adb("logcat", "-d").stdout
    (args.output / "logcat.txt").write_bytes(logs)
    (args.output / "screen.png").write_bytes(adb("exec-out", "screencap", "-p").stdout)
    if not adb("shell", "pidof", PACKAGE, check=False).stdout.strip():
        raise SystemExit("Takt process exited after launch; inspect logcat")
    text = logs.decode("utf-8", errors="replace")
    for marker in ("FATAL EXCEPTION", "Traceback (most recent call last):", "Unhandled Exception"):
        if marker in text:
            raise SystemExit(f"Runtime error in logcat: {marker}")
    print("APK installed and launch survived; inspect screen.png for the first screen")
