"""Build the native APK, including the local geofence extension and updated stamp."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build

if __name__ == "__main__":
    build.write_native_stamp(ROOT)
    flet = build.find_flet(ROOT)
    subprocess.run([str(flet), "build", "apk", "--yes", "--exclude", "dist", ".venv", "tests",
                    *sys.argv[1:]], cwd=ROOT, check=True)
