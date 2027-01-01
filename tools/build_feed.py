#!/usr/bin/env python3
"""Generate a preset feed manifest, digests included.

Digests are mandatory, and computing them by hand is the kind of step that
gets skipped once and breaks the feed for everyone. Run this instead.

    python tools/build_feed.py path/to/presets

It reads every *.json in the directory except index.json, takes the name and
description from each file, carries the revision forward from the existing
manifest, and writes index.json with a sha-256 for each entry.

Bumping a revision is the one thing it will not do for you, because only you
know whether an edit is worth re-downloading. Pass --bump to raise the
revision of every preset whose digest changed since the last manifest.

If the directory has a tags.toml, each preset's tags come from it, one line
a preset: christmas-garland = ["greeting", "elegant", "green"]. They go in
the manifest and not in the preset files, so changing them needs no new
revision.
"""
import argparse
import hashlib
import json
import re
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

# This checkout's words for tags, whichever htmail is installed.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from htmail import tags as vocabulary

TAGS_FILE = "tags.toml"
SLUG = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
SCHEMA = 1
# Must match feed.MAX_SLUG. A longer id produces a manifest that every client
# refuses, which is a worse failure than refusing to write it here.
MAX_SLUG = 64


class UnreadableManifest(Exception):
    pass


def load_existing(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        # Treating this as "no previous manifest" reset every revision to 1,
        # which means nobody who already installed would ever see an update.
        raise UnreadableManifest(
            f"{path} exists but cannot be read ({exc}). Refusing to continue: "
            "regenerating from scratch would reset every revision to 1 and "
            "no existing install would ever update. Fix or delete it."
        ) from exc
    if not isinstance(manifest, dict):
        raise UnreadableManifest(f"{path} is not a JSON object")
    return {e["id"]: e for e in manifest.get("presets", [])
            if isinstance(e, dict) and "id" in e}


def _wrong_with(slug: str, given) -> list[str]:
    """What is wrong with one line of tags.toml."""
    if not isinstance(given, list):
        return [f"'{slug}' must be a list of tags"]
    if not given:
        return [f"'{slug}' has no tags"]
    found = []
    for tag in given:
        if not isinstance(tag, str) or not vocabulary.TAG.match(tag):
            found.append(f"'{slug}': {tag!r} is not a tag")
        elif tag not in vocabulary.KNOWN:
            found.append(f"'{slug}': '{tag}' is not one of the tags in "
                         "htmail/tags.py")
    found += [f"'{slug}' has '{tag}' twice" for tag in vocabulary.clean(given)
              if given.count(tag) > 1]
    if len(given) > vocabulary.MAX_TAGS:
        found.append(f"'{slug}' has {len(given)} tags, over the "
                     f"{vocabulary.MAX_TAGS} a client shows")
    return found


def load_tags(directory: Path) -> tuple[dict | None, list[str]]:
    """({id: tags}, what is wrong with them), or (None, []) when the
    directory has no tags.toml."""
    path = directory / TAGS_FILE
    if not path.exists():
        return None, []
    try:
        lines = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"{TAGS_FILE} cannot be read: {exc}"]
    except tomllib.TOMLDecodeError as exc:
        return None, [f"{TAGS_FILE} is not valid TOML: {exc}"]
    presets = {p.stem for p in directory.glob("*.json")
               if p.name != "index.json"}
    wrong = [*(f"'{slug}' has no preset file" for slug in lines
               if slug not in presets),
             *(f"'{slug}' has no line" for slug in sorted(presets)
               if slug not in lines),
             *(problem for slug, given in lines.items()
               for problem in _wrong_with(slug, given))]
    return lines, [f"{TAGS_FILE}: {problem}" for problem in wrong]


def build(directory: Path, bump: bool) -> dict:
    index_path = directory / "index.json"
    previous = load_existing(index_path)

    tags, problems = load_tags(directory)
    entries = []
    for path in sorted(directory.glob("*.json")):
        if path.name == "index.json":
            continue

        slug = path.stem
        if not SLUG.match(slug):
            problems.append(
                f"{path.name}: '{slug}' is not a valid id (lowercase letters, "
                "digits and single hyphens only)")
            continue
        if len(slug) > MAX_SLUG:
            problems.append(
                f"{path.name}: the id is {len(slug)} characters, over the "
                f"{MAX_SLUG} limit -- clients refuse the whole manifest")
            continue

        raw_bytes = path.read_bytes()
        try:
            document = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            problems.append(f"{path.name}: not valid JSON ({exc})")
            continue

        name = document.get("name") or slug.replace("-", " ").title()
        if not isinstance(name, str) or not name.strip():
            problems.append(
                f"{path.name}: 'name' must be a non-empty string, got "
                f"{name!r} -- every client would reject the whole manifest")
            continue

        description = document.get("description", "")
        if not isinstance(description, str):
            problems.append(
                f"{path.name}: 'description' must be a string, got "
                f"{description!r}")
            continue

        digest = hashlib.sha256(raw_bytes).hexdigest()
        was = previous.get(slug)
        revision = (was or {}).get("revision", 1)
        if not isinstance(revision, int) or isinstance(revision, bool) \
                or revision < 1:
            problems.append(
                f"{path.name}: the previous manifest has revision "
                f"{revision!r} for '{slug}'; every client refuses a manifest "
                "whose revision is not a positive integer. Fix index.json.")
            continue
        # A preset that is not in the previous manifest is new, which is drift
        # too -- it was silently reported as unchanged before.
        changed = was is None or was.get("sha256") != digest
        if changed and was is not None and bump:
            revision += 1

        entries.append({
            "id": slug,
            "name": name.strip(),
            "revision": revision,
            "description": description,
            "file": path.name,
            "sha256": digest,
            **({} if tags is None else {"tags": tags.get(slug)}),
            "_changed": changed,
        })

    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        raise SystemExit(1)

    if not entries:
        print(f"error: no preset files found in {directory}", file=sys.stderr)
        raise SystemExit(1)

    return {"schema": SCHEMA, "updated": datetime.now(UTC).date().isoformat(),
            "presets": entries}


def compare(directory: Path, bump: bool
            ) -> tuple[dict, list[str], list[str], list[str]]:
    """The manifest the files in `directory` call for, and how the one on
    disk differs from it: ids added or edited since it was written, ids that
    only have other tags, and ids it still lists whose file is gone. Raises
    UnreadableManifest."""
    previous = load_existing(directory / "index.json")
    manifest = build(directory, bump=bump)
    changed = [e["id"] for e in manifest["presets"] if e.pop("_changed")]
    retagged = [e["id"] for e in manifest["presets"]
                if e["id"] not in changed
                and e.get("tags") != previous[e["id"]].get("tags")]
    removed = sorted(set(previous) - {e["id"] for e in manifest["presets"]})
    return manifest, changed, retagged, removed


def drift(directory: Path) -> tuple[list[str], list[str]]:
    """What the manifest in `directory` no longer describes: (changed,
    removed). Both empty means it is current."""
    _, changed, retagged, removed = compare(directory, bump=False)
    return changed + retagged, removed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path,
                        help="directory holding the preset .json files")
    parser.add_argument("--bump", action="store_true",
                        help="raise the revision of every changed preset")
    parser.add_argument("--check", action="store_true",
                        help="report drift and exit non-zero; write nothing")
    args = parser.parse_args()

    if not args.directory.is_dir():
        raise SystemExit(f"error: {args.directory} is not a directory")

    try:
        manifest, changed, retagged, removed = compare(args.directory,
                                                       bump=args.bump)
    except UnreadableManifest as exc:
        raise SystemExit(f"error: {exc}")

    if args.check:
        if changed or retagged or removed:
            if retagged:
                print("tagged differently since the manifest: "
                      + ", ".join(retagged))
            if changed:
                print("added or edited since the manifest: "
                      + ", ".join(changed))
            if removed:
                print("in the manifest but no longer on disk: "
                      + ", ".join(removed))
            print("run without --check to regenerate")
            raise SystemExit(1)
        print("manifest is up to date")
        return

    target = args.directory / "index.json"
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")

    print(f"wrote {target} with {len(manifest['presets'])} presets")
    for entry in manifest["presets"]:
        marker = "*" if entry["id"] in changed + retagged else " "
        print(f"  {marker} {entry['id']:20} r{entry['revision']}  "
              f"{entry['sha256'][:12]}...")
    if removed:
        print()
        print("dropped from the manifest (file no longer present): "
              + ", ".join(removed))
    if changed and not args.bump:
        print()
        print("changed since the last manifest: " + ", ".join(changed))
        print("their revisions were left alone -- re-run with --bump if these "
              "edits should reach people who already installed them")


if __name__ == "__main__":
    main()
