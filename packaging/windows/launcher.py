"""Entry point of the Windows package: `konkikai --app`, logging to a file.

The package is built without a console,
so everything that would be printed there goes to `konkikai.log` next to the executable.
"""

import contextlib
import sys
from pathlib import Path

from konkikai.__main__ import main

if __name__ == "__main__":
    with contextlib.suppress(OSError):
        sys.stdout = sys.stderr = (Path(sys.executable).parent / "konkikai.log").open(
            "w", encoding="utf-8", errors="replace", buffering=1
        )
    sys.exit(main(["--app", *sys.argv[1:]]))
