"""Verify pinned upstream inputs and compare fonts across upstream releases."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tomllib

from fontTools.ttLib import TTFont

from feature_defaults import SUPPORTED
from measure_stems import measure_font

ROOT = Path(__file__).resolve().parent


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_head(folder):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={folder.as_posix()}", "-C", folder, "rev-parse", "HEAD"],
        text=True,
    ).strip()


def check_lock():
    lock = tomllib.loads((ROOT / "sources.lock.toml").read_text("utf8"))
    checks = []
    for key, folder in (("maple", ROOT / "upstream/maple"), ("wenkai_gb", ROOT / "upstream/wenkai")):
        actual = git_head(folder)
        expected = lock[key]["commit"]
        if actual != expected:
            raise ValueError(f"{key} commit mismatch: expected {expected}, got {actual}")
        checks.append((key, actual[:12]))
    for kind in ("light", "regular", "medium"):
        path = ROOT / "upstream/wenkai" / lock["wenkai_gb"][kind]
        if sha256(path) != lock["wenkai_gb"][kind + "_sha256"]:
            raise ValueError(f"WenKai checksum mismatch: {path.name}")
        checks.append((path.name, "ok"))
    iso_dir = ROOT / lock["iosevka"]["directory"]
    for name, expected in lock["iosevka"]["sha256"].items():
        if sha256(iso_dir / name) != expected:
            raise ValueError(f"Iosevka checksum mismatch: {name}")
        checks.append((name, "ok"))
    for name, expected in lock["nerd_fonts"]["sha256"].items():
        if sha256(ROOT / name) != expected:
            raise ValueError(f"NerdFonts notice mismatch: {name}")
        checks.append((name, "ok"))
    return checks


def compare_fonts(old_path, new_path):
    with TTFont(old_path, lazy=True) as old, TTFont(new_path, lazy=True) as new:
        old_cps, new_cps = set(old.getBestCmap()), set(new.getBestCmap())
        old_tags = {r.FeatureTag for r in old["GSUB"].table.FeatureList.FeatureRecord}
        new_tags = {r.FeatureTag for r in new["GSUB"].table.FeatureList.FeatureRecord}
        old_m, new_m = measure_font(old_path), measure_font(new_path)
        return {
            "old": old_path.name,
            "new": new_path.name,
            "added_codepoints": len(new_cps - old_cps),
            "removed_codepoints": len(old_cps - new_cps),
            "added_features": sorted(new_tags - old_tags),
            "removed_features": sorted(old_tags - new_tags),
            "missing_supported_tags": [t for t in SUPPORTED if t not in new_tags and t in old_tags],
            "H_stem_delta": round(sum(new_m["H"]["vertical_stems"]) / len(new_m["H"]["vertical_stems"])
                                  - sum(old_m["H"]["vertical_stems"]) / len(old_m["H"]["vertical_stems"]), 2),
            "han_stem_delta": round(new_m["十"]["vertical_stems"][0] - old_m["十"]["vertical_stems"][0], 2),
        }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check-lock", action="store_true", help="Verify upstream commits and file SHA-256 digests")
    cli.add_argument("--old", type=Path, help="Baseline TTF or directory")
    cli.add_argument("--new", type=Path, help="Updated TTF or directory")
    args = cli.parse_args()
    if args.check_lock:
        for item, status in check_lock():
            print(f"{item}: {status}")
    if args.old and args.new:
        if args.old.is_dir() and args.new.is_dir():
            rows = [compare_fonts(p, args.new / p.name) for p in sorted(args.old.glob("*.ttf"))
                    if (args.new / p.name).is_file()]
        else:
            rows = [compare_fonts(args.old, args.new)]
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    if not args.check_lock and not (args.old and args.new):
        cli.print_help()


if __name__ == "__main__":
    main()
