r"""Build the portable zip: .venv-build\Scripts\python.exe build.py"""

import shutil
import sys
import zipfile
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent
APP = ROOT / "dist" / "DWRewards"

# A rebuild wipes dist, so never throw away logins someone stored there.
if (APP / "accounts.json").exists() or (APP / "profiles").exists():
    sys.exit(f"{APP} holds account data. Move it away first.")

PyInstaller.__main__.run(
    [
        str(ROOT / "gui.py"),
        "--name=DWRewards",
        "--windowed",
        "--noconfirm",
        "--clean",
        f"--distpath={ROOT / 'dist'}",
        f"--workpath={ROOT / 'build'}",
        f"--specpath={ROOT / 'build'}",
    ]
)
shutil.copy(ROOT / "portable_readme.txt", APP / "使用说明.txt")

# Zip right after building, so no profile or log can end up in the release.
archive = ROOT / "dist" / "DWRewards-portable.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
    for path in sorted(APP.rglob("*")):
        if path.is_file():
            bundle.write(path, path.relative_to(APP.parent))
print(archive, f"{archive.stat().st_size / 1e6:.1f} MB")
