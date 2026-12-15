"""Build the public static site into dist/ for Cloudflare Workers static assets.

Only the page shell, the site's own assets and the committed public export in
site/data (see llmoose-export-public) are published. Nothing from runs/ or .env
is copied. There is no SPA fallback, so the shell is written at every route.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DIST = ROOT / "dist"
SHELL = "index.html"
LEGACY = ("benchmark", "game")  # old URLs; the router forwards them
LEGACY_COMPETITION = "pilot-v1"  # /game/?id=… links predate competition routes
LAB = "lab"  # site/data/lab: training-lab games, not a competition
SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Cloudflare reads these from the asset directory.
HEADERS = """\
/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: DENY
"""


def slug(name: str) -> str:
    """URL slug for a model name; site/lib/format.js slug() must agree."""
    return re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-")


def _segment(value: str, what: str) -> str:
    if not SEGMENT.match(value) or ".." in value:
        raise ValueError(f"unsafe {what} for a URL path: {value!r}")
    return value


def competitions() -> list[dict]:
    """Every exported competition in site/data, newest first."""
    found = []
    for results_path in sorted((SITE / "data").glob("*/results.json")):
        if results_path.parent.name == LAB:
            continue
        results = json.loads(results_path.read_text(encoding="utf-8"))
        comp = _segment(results_path.parent.name, "competition")
        games = [g["id"] for g in results.get("games", [])]
        games += [p.stem for p in (results_path.parent / "games").glob("*.json") if p.stem not in games]
        found.append({
            "slug": comp,
            "id": results.get("competition", {}).get("id", comp),
            "generated_at": results.get("generated_at", ""),
            "games": [_segment(g, "game id") for g in games],
            "models": [{**m, "slug": _segment(m.get("slug") or slug(m["name"]), "model slug")} for m in results.get("models", [])],
        })
    if not found:
        raise SystemExit("no site/data/*/results.json to publish")
    return sorted(found, key=lambda c: (c["generated_at"], c["slug"]), reverse=True)


def manifest(comps: list[dict]) -> dict:
    """The route index the client router and data loader read."""
    models: dict[str, dict] = {}
    for comp in comps:
        for m in comp["models"]:
            entry = models.setdefault(m["slug"], {
                "slug": m["slug"], "name": m["name"], "model": m.get("model", m["name"]),
                "provider": m.get("provider"), "competitions": [],
            })
            entry["competitions"].append(comp["slug"])
    return {
        "latest": comps[0]["slug"],
        "legacy_competition": LEGACY_COMPETITION,
        "competitions": [{k: c[k] for k in ("slug", "id", "generated_at")} | {"games": len(c["games"])} for c in comps],
        "models": sorted(models.values(), key=lambda m: m["name"]),
    }


def lab_games() -> list[str]:
    """Game IDs of the training-lab export, if there is one."""
    path = SITE / "data" / LAB / "results.json"
    if not path.exists():
        return []
    results = json.loads(path.read_text(encoding="utf-8"))
    return [_segment(g["id"], "game id") for g in results["games"]]


def routes(comps: list[dict]) -> list[str]:
    """Every directory that gets a copy of the page shell."""
    lab = lab_games()
    paths = ["", "models", *LEGACY, *([LAB, *(f"{LAB}/games/{g}" for g in lab)] if lab else [])]
    for comp in comps:
        base = f"c/{comp['slug']}"
        paths += [base, f"{base}/games", *(f"{base}/games/{g}" for g in comp["games"])]
        paths += [f"models/{m['slug']}" for m in comp["models"]]
    return list(dict.fromkeys(paths))


def main() -> None:
    comps = competitions()
    index = manifest(comps)
    latest = index["latest"]
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(SITE, DIST / "assets", ignore=shutil.ignore_patterns("data", SHELL, ".*"))
    (DIST / "assets" / "manifest.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    shutil.copytree(SITE / "data", DIST / "data")
    shell = (SITE / SHELL).read_text(encoding="utf-8").replace("__LATEST__", latest)
    paths = routes(comps)
    for path in paths:
        (DIST / path).mkdir(parents=True, exist_ok=True)
        (DIST / path / "index.html").write_text(shell, encoding="utf-8")
    (DIST / "_headers").write_text(HEADERS)
    (DIST / "_redirects").write_text(
        f"/benchmark/ /c/{latest}/ 302\n/benchmark /c/{latest}/ 302\n/c/latest/* /c/{latest}/:splat 302\n"
    )
    size = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file())
    print(f"Built {DIST.relative_to(ROOT)}/ ({len(paths)} pages, {size:,} bytes)")


if __name__ == "__main__":
    main()
