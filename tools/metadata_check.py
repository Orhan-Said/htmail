"""Checks the metadata of the files release.yml is about to upload.

    python tools/metadata_check.py dist

Every wheel and sdist in the folder must have metadata PyPI accepts, and the
README in it, marked as Markdown, so the project page shows it. PyPI renders
any Markdown, so its text is not checked.

The rules for each field are those of packaging, which PyPI and twine use
too. Unlike release_check.py this needs it installed. It is in
release-requirements.txt, next to the build tools.
"""
import argparse
import sys
import tarfile
import zipfile
from pathlib import Path

from packaging.metadata import Metadata


def _read(path: Path) -> bytes:
    """The one METADATA of a wheel, or the top PKG-INFO of an sdist."""
    if path.name.endswith(".whl"):
        with zipfile.ZipFile(path) as wheel:
            found = [name for name in wheel.namelist() if name.count("/") == 1
                     and name.endswith(".dist-info/METADATA")]
            if len(found) == 1:
                return wheel.read(found[0])
    elif path.name.endswith(".tar.gz"):
        with tarfile.open(path) as sdist:
            found = [entry for entry in sdist if entry.isfile()
                     and entry.name.count("/") == 1
                     and entry.name.endswith("/PKG-INFO")]
            if len(found) == 1:
                return sdist.extractfile(found[0]).read()
    else:
        raise ValueError("not a wheel or an sdist")
    raise ValueError("has no single METADATA or PKG-INFO")


def problems(path: Path) -> list[str]:
    """What is wrong with the file's metadata, nothing if it is fine."""
    try:
        metadata = Metadata.from_email(_read(path))
    except ExceptionGroup as group:
        return [str(exc) for exc in group.exceptions]
    except (ValueError, zipfile.BadZipFile, tarfile.TarError) as exc:
        return [str(exc)]
    if not (metadata.description or "").strip():
        return ["has no README"]
    kind = (metadata.description_content_type or "").split(";")[0].strip()
    if kind.lower() != "text/markdown":
        return [f"its README is marked {kind or 'as nothing'}, not Markdown"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="metadata_check", description="Checks run before an upload.")
    parser.add_argument("dist", type=Path, help="the folder of built files")
    dist = parser.parse_args(argv).dist
    # The uploads' dist/* glob skips dot-files, so they are left out here too.
    files = sorted(path for path in dist.iterdir()
                   if not path.name.startswith("."))
    if not files:
        print(f"metadata check: nothing to check in {dist}", file=sys.stderr)
        return 1
    failed = False
    for path in files:
        found = problems(path)
        for problem in found:
            print(f"metadata check: {path.name}: {problem}", file=sys.stderr)
        if not found:
            print(f"metadata check: {path.name} ok")
        failed = failed or bool(found)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
