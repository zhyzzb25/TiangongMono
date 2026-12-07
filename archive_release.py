"""Archive a completed release with its original paths and a verified SHA-256 manifest."""

import argparse
import hashlib
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def archive(version, snapshot=None, current_files=False):
    if not re.fullmatch(r"v\d{1,4}\.\d{3}", version):
        raise ValueError("Expected a version in the form vX.YYY")
    release = DIST / version
    if not all((release / name).is_file() for name in ("TiangongMono.ttc", "TiangongMonoDW.ttc")):
        raise ValueError(f"Missing release collections in {release}")
    files = {}
    for folder in (release, DIST / ("review-" + version)):
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                files[path.relative_to(ROOT).as_posix()] = path
    if snapshot:
        if not snapshot.is_dir():
            raise ValueError(f"Missing snapshot {snapshot}")
        for path in sorted(snapshot.iterdir()):
            if path.is_file():
                files[path.name] = path
    if current_files:
        config = tomllib.loads((ROOT / "regular.toml").read_text("utf8"))
        if "v" + config["release"]["version"] != version:
            raise ValueError("Root configuration does not match the requested version")
        for pattern in ("*.py", "*.toml", "*.md", "*.html", "requirements.txt"):
            for path in sorted(ROOT.glob(pattern)):
                files[path.name] = path
    hashes = {}
    for name, path in files.items():
        with path.open("rb") as stream:
            hashes[name] = digest(stream)
    manifest = "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items())).encode()
    history = DIST / "history"
    history.mkdir(exist_ok=True)
    target = history / f"TiangongMono-{version}.zip"

    def verify(path):
        with ZipFile(path) as z:
            if sorted(z.namelist()) != sorted([*files, "SHA256SUMS.txt"]) or z.read("SHA256SUMS.txt") != manifest:
                raise ValueError(f"Archive inventory differs: {path}")
            for name, expected in hashes.items():
                with z.open(name) as entry:
                    if digest(entry) != expected:
                        raise ValueError(f"Archive checksum mismatch: {name}")

    if target.exists():
        verify(target)
    else:
        with NamedTemporaryFile(dir=history, suffix=".partial", delete=False) as temp:
            pending = Path(temp.name)
        try:
            with ZipFile(pending, "w", compression=ZIP_DEFLATED, compresslevel=1) as z:
                for name, path in files.items():
                    z.write(path, name)
                z.writestr("SHA256SUMS.txt", manifest)
            verify(pending)
            pending.rename(target)
        finally:
            pending.unlink(missing_ok=True)
    print(f"{target}: {len(hashes)} files verified", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("version")
    source = cli.add_mutually_exclusive_group()
    source.add_argument("--snapshot", type=Path, help="Directory of matched, version-specific root files")
    source.add_argument("--current-files", action="store_true", help="Include the current project's build, guide and preview files")
    args = cli.parse_args()
    archive(args.version, args.snapshot, args.current_files)
