"""Build the BetterNCM plugin archive from the checked-in source."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "plugins" / "netease-album-tracking"


def main() -> None:
    manifest = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    archive = ROOT / "dist" / f"{manifest['slug']}-{manifest['version']}.plugin"
    archive.parent.mkdir(exist_ok=True)
    with ZipFile(archive, "w", ZIP_DEFLATED) as plugin:
        for name in ("manifest.json", "main.js"):
            plugin.write(SOURCE / name, name)
    print(archive)


if __name__ == "__main__":
    main()
