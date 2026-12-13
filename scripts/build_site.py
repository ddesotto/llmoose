"""Build the public static site into dist/ for Cloudflare Workers static assets.

Only the files listed here are published: the page shell, its assets, and the
committed public export in site/data (see llmoose-export-public). Nothing from
runs/ or .env is copied.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DIST = ROOT / "dist"
PAGES = ("game", "benchmark")
ASSETS = ("site.css", "site.js", "m6x11.ttf", "m6x11-LICENSE.txt")

# Cloudflare reads these from the asset directory.
HEADERS = """\
/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: DENY
"""
REDIRECTS = "/ /benchmark/ 302\n"


def main() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    (DIST / "assets").mkdir(parents=True)
    for page in PAGES:
        (DIST / page).mkdir()
        shutil.copyfile(SITE / "index.html", DIST / page / "index.html")
    for name in ASSETS:
        shutil.copyfile(SITE / name, DIST / "assets" / name)
    shutil.copytree(SITE / "data", DIST / "data")
    (DIST / "_headers").write_text(HEADERS)
    (DIST / "_redirects").write_text(REDIRECTS)
    size = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file())
    print(f"Built {DIST.relative_to(ROOT)}/ ({size:,} bytes)")


if __name__ == "__main__":
    main()
