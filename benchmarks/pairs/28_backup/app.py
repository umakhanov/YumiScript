# Packs a folder into backups/NAME-DATE-TIME.zip and keeps the three newest.  Argument: the folder.
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

folder = Path(sys.argv[1])
backups = Path("backups")
backups.mkdir(exist_ok=True)
name = f"{folder.name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
shutil.make_archive(str(backups / name), "zip", folder)
print(f"made {name}.zip")
for old in sorted(backups.iterdir())[:-3]:
    old.unlink()
    print(f"removed {old.name}")
