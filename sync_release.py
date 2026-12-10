"""Check or synchronize release version references and TTC checksums from regular.toml."""

import argparse
import hashlib
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parent
TRACKED_FILES = ("README.md", "发行说明.md", "构建与维护.md", "preview.html", ".gitignore")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_ttcs(config):
    version = config["release"]["version"]
    release_dir = ROOT / "dist" / f"v{version}"
    paths = []
    for suffix in ("", "-Basic"):
        for k in config["build"]["width_profiles"]:
            paths.append(release_dir / (config["profiles"][k]["family"].replace(" ", "") + suffix + ".ttc"))
    return paths


def check_sync(config, check_checksums=True):
    version = config["release"]["version"]
    credit = config["release"]["credit"]
    errors = []
    for name in TRACKED_FILES:
        text = (ROOT / name).read_text("utf8")
        refs = set(re.findall(r"dist/v(\d+\.\d{3})", text))
        if refs != {version}:
            errors.append(f"{name}: expected dist/v{version}, found {sorted(refs)}")
    preview = (ROOT / "preview.html").read_text("utf8")
    if credit not in preview or f"v{version}" not in preview:
        errors.append("preview.html: missing current version or credit")
    ofl = (ROOT / "OFL.txt").read_text("utf8")
    if "Cyano Hao" in ofl or "Adobe" in ofl:
        errors.append("OFL.txt: unexpected CJK template copyright notice")
    if check_checksums:
        notes = (ROOT / "发行说明.md").read_text("utf8")
        for ttc in expected_ttcs(config):
            if ttc.is_file():
                size_text = f"{ttc.stat().st_size:,}"
                digest = sha256(ttc)
                if size_text not in notes or digest not in notes:
                    errors.append(f"发行说明.md: missing or stale checksum/size for {ttc.name}")
    if errors:
        raise ValueError("\n".join(errors))


def write_sync(config):
    version = config["release"]["version"]
    for name in TRACKED_FILES:
        path = ROOT / name
        text = path.read_text("utf8")
        updated = re.sub(r"dist/v\d+\.\d{3}", f"dist/v{version}", text)
        if name == "preview.html":
            updated = re.sub(r"(天工等宽 |Tiangong Mono · |· )v\d+\.\d{3}", rf"\1v{version}", updated)
        if updated != text:
            path.write_text(updated, "utf8")
    notes_path = ROOT / "发行说明.md"
    notes = notes_path.read_text("utf8")
    notes = re.sub(r"^# 天工等宽 \d+\.\d{3}", f"# 天工等宽 {version}", notes, count=1, flags=re.M)
    for ttc in expected_ttcs(config):
        if ttc.is_file():
            size_text = f"{ttc.stat().st_size:,}"
            digest = sha256(ttc)
            notes = re.sub(
                rf"\|\s*{re.escape(ttc.name)}\s*\|\s*[0-9,]+\s*\|\s*`[0-9a-f]{{64}}`\s*\|",
                f"| {ttc.name} | {size_text} | `{digest}` |",
                notes,
            )
    notes_path.write_text(notes, "utf8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Verify version references, OFL, and TTC checksums")
    mode.add_argument("--write", action="store_true", help="Update version references and TTC checksums")
    cli.add_argument("--skip-checksums", action="store_true",
                     help="Skip TTC size and SHA-256 verification (for cross-platform CI)")
    args = cli.parse_args()
    if args.write and args.skip_checksums:
        cli.error("--skip-checksums cannot be used with --write")
    config = tomllib.loads((ROOT / "regular.toml").read_text("utf8"))
    if args.write:
        write_sync(config)
    check_sync(config, check_checksums=not args.skip_checksums)
    print(f"Release metadata check passed for v{config['release']['version']}")


if __name__ == "__main__":
    main()
