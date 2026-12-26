"""dist/notes.md (šios versijos naujienos iš README.txt + runtime žymė) ir dist/version.txt. Po build_dist.py."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lth_timing import VERSION  # noqa: E402


def main(dist: str):
    with open(os.path.join(ROOT, "packaging", "README.txt"), encoding="utf-8") as fh:
        m = re.search(r"New in " + re.escape(VERSION) + r"\n-+\n(.*?)(?:\nNew in |\Z)", fh.read(), re.S)
    with open(os.path.join(dist, "release-runtime.txt"), encoding="utf-8") as fh:
        runtime = fh.read().strip()
    with open(os.path.join(dist, "notes.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write((m.group(1).strip() if m else f"LTH Overlays {VERSION}") + f"\n\n{runtime}\n")
    with open(os.path.join(dist, "version.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
