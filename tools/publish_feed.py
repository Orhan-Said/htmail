#!/usr/bin/env python3
"""Publish the preset pack in feed/ to the directory a website serves.

    python tools/publish_feed.py ../portfolio/public/htmail/presets --art DIR

Every client that presses Get more reads what this writes, so it first checks
the pack the way a client will: the manifest describes its files, every
digest and size cap holds, and every preset is a valid document, links
included. Then it compares with what is already published and refuses
anything that would strand people who installed before: a revision that goes
down, or a preset edited under a revision they already have, which no client
would ever download. Pictures from the feed's own art/ folder are checked
too: each must be in the folder --art names or already published, and one
that is published may not change. It renders a preview of each preset, and
only once all of that has passed does it write.

It never deletes a file and never runs git. It ends by saying what to commit.
"""
import argparse
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

import feed_art
from build_feed import UnreadableManifest, drift
from feed_previews import PreviewError, png_size, screenshots

from htmail import feed
from htmail.render.document import render_document
from htmail.store import place_exclusively

REPO_ROOT = Path(__file__).resolve().parent.parent
PREVIEWS = "previews"


class Refused(Exception):
    """Why the pack cannot go out. Nothing has been written."""


class Stopped(Exception):
    """Why the writing stopped among the pictures, before any preset."""


def _read_json(body: bytes, what: str):
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise Refused(f"{what} is not valid JSON: {exc}") from exc


def load_pack(source: Path) -> tuple[dict, dict[str, bytes]]:
    """The validated manifest and {filename: bytes} for it and every preset."""
    try:
        changed, removed = drift(source)
    except UnreadableManifest as exc:
        raise Refused(str(exc)) from exc
    if changed or removed:
        found = []
        if changed:
            found.append("added or edited since it was built: "
                         + ", ".join(changed))
        if removed:
            found.append("listed but no longer on disk: " + ", ".join(removed))
        raise Refused(
            f"the manifest in {source} does not describe its files ("
            + "; ".join(found) + "). Rebuild it: python tools/build_feed.py "
            f"{source}, with --bump if people who already installed should "
            "get the edit")

    manifest_bytes = (source / "index.json").read_bytes()
    if len(manifest_bytes) > feed.MANIFEST_MAX:
        raise Refused(f"index.json is over the {feed.MANIFEST_MAX:,} byte "
                      "limit every client applies")
    try:
        manifest = feed.validate_manifest(
            _read_json(manifest_bytes, "index.json"))
    except feed.FeedError as exc:
        raise Refused(f"index.json: {exc}") from exc

    files, total = {"index.json": manifest_bytes}, 0
    for entry in manifest["presets"]:
        name = entry["file"]
        body = (source / name).read_bytes()
        if len(body) > feed.PRESET_MAX:
            raise Refused(f"{name} is over the {feed.PRESET_MAX:,} byte limit")
        if hashlib.sha256(body).hexdigest() != entry["sha256"]:
            raise Refused(f"{name} does not match its digest in index.json")
        raw = _read_json(body, name)
        if not isinstance(raw, dict):
            raise Refused(f"{name} is not a JSON object")
        try:
            feed.preset_document(raw)
        except ValueError as exc:   # DocumentError and InvalidURL alike
            raise Refused(f"{name}: {exc}") from exc
        total += len(body)
        files[name] = body
    if total > feed.INSTALL_MAX:
        raise Refused(f"the pack is {total:,} bytes, over the "
                      f"{feed.INSTALL_MAX:,} byte install limit")
    return manifest, files


def check_published(target: Path, manifest: dict, source: Path) -> None:
    """Refuse what would leave existing installs behind."""
    path = target / "index.json"
    if not path.exists():
        return
    try:
        published = feed.validate_manifest(
            _read_json(path.read_bytes(), str(path)))
    except (Refused, feed.FeedError) as exc:
        raise Refused(
            f"{path} is there but is not a manifest this build reads ({exc}). "
            "Move it aside if you mean to replace it.") from exc

    was = {e["id"]: e for e in published["presets"]}
    problems = []
    for entry in manifest["presets"]:
        old = was.get(entry["id"])
        if old is None:
            continue
        if entry["revision"] < old["revision"]:
            problems.append(
                f"{entry['id']}: this pack has revision {entry['revision']} "
                f"but revision {old['revision']} is published. Clients "
                "refuse a downgrade, so nobody would get it; give it a "
                f"revision above {old['revision']} in {source / 'index.json'}")
        elif entry["revision"] == old["revision"] \
                and entry["sha256"] != old["sha256"]:
            problems.append(
                f"{entry['id']}: edited, but revision {entry['revision']} is "
                "already published. Clients only download a higher revision, "
                "so people who installed it would never get this edit. Run: "
                f"python tools/build_feed.py {source} --bump")
    if problems:
        raise Refused("\n".join(problems))


def documents_of(manifest: dict, files: dict[str, bytes]) -> dict[str, dict]:
    """{id: document} for a pack load_pack has already validated."""
    return {entry["id"]: feed.preset_document(
                json.loads(files[entry["file"]].decode("utf-8")))
            for entry in manifest["presets"]}


def load_art(documents: dict[str, dict], supplied: Path | None,
             target: Path) -> tuple[dict[str, bytes], set[str]]:
    try:
        return feed_art.collect(documents, supplied, target / feed_art.FOLDER)
    except feed_art.ArtError as exc:
        raise Refused(str(exc)) from exc


def render_previews(manifest: dict, documents: dict[str, dict],
                    pictures: dict[str, bytes]) -> dict:
    """{relative path: bytes} for previews/<id>.png and previews.json."""
    try:
        shots = screenshots(
            {slug: render_document(doc) for slug, doc in documents.items()},
            {feed_art.ART_URL + name: body
             for name, body in pictures.items()})
        out, index = {}, {}
        for entry in manifest["presets"]:
            png = shots[entry["id"]]
            width, height = png_size(png)
            # The digest of the file the preview was made from, so the site
            # can refuse to build with a preview of an older version.
            index[entry["id"]] = {"sha256": entry["sha256"],
                                  "width": width, "height": height}
            out[f"{PREVIEWS}/{entry['id']}.png"] = png
    except PreviewError as exc:
        raise Refused(f"previews: {exc}") from exc
    out[f"{PREVIEWS}/previews.json"] = (
        json.dumps(index, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return out


def _is_art(name: str) -> bool:
    return name.startswith(f"{feed_art.FOLDER}/")


def _put_new(partial: Path, path: Path, body: bytes) -> None:
    """Give the file its name unless something has it, in one step, so that
    of two publishes at once only one gets the name."""
    try:
        place_exclusively(partial, path)
    except FileExistsError:
        if path.read_bytes() != body:
            raise Stopped(
                f"{path} was not there a moment ago, and now another picture "
                "is published under that name. Give the new picture a new "
                "name") from None


def write(target: Path, files: dict[str, bytes]) -> None:
    # Whatever leads to a file goes out after it: previews.json after the
    # screenshots, and the manifest last. Until that is written, clients
    # still see the old one, and everything it leads to is in place.
    last = (f"{PREVIEWS}/previews.json", "index.json")

    def order(name):
        return (last.index(name) + 1 if name in last else 0,
                not _is_art(name), name)

    for name in sorted(files, key=order):
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        # Whole or not at all: half a picture left by a full disk would be
        # taken for the published one, and the real one then refused. The
        # name is this write's own, in case two publishes run at once.
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
        try:
            partial.write_bytes(files[name])
            if _is_art(name):
                _put_new(partial, path, files[name])
            else:
                os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)


def leftovers(target: Path, written: set[str], skipped_previews: bool):
    found = []
    for path in sorted(p for p in target.rglob("*") if p.is_file()):
        name = path.relative_to(target).as_posix()
        if name in written:
            continue
        if skipped_previews and name.startswith(f"{PREVIEWS}/"):
            continue
        found.append(name)
    return found


def _repository_of(path: Path) -> Path | None:
    for candidate in (path, *path.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _report(target, manifest, pictures, new_pictures, stale,
            skipped_previews):
    print(f"published {len(manifest['presets'])} presets to {target}")
    for entry in manifest["presets"]:
        print(f"  {entry['id']:24} r{entry['revision']}  "
              f"{entry['sha256'][:12]}...")
    if pictures:
        print(f"\npictures: {len(pictures)} in use, {len(new_pictures)} new")
    if skipped_previews:
        print("\npreviews were not regenerated (--skip-previews); a site "
              "that checks them will refuse stale ones")
    retired = [name for name in stale
               if _is_art(name) and name.endswith(".png")]
    others = [name for name in stale if name not in retired]
    if others:
        print("\nalready there and not part of this feed (left alone): "
              + ", ".join(others))
    if retired:
        print("\npictures no preset uses now, but keep these: emails already "
              "sent may still show them: " + ", ".join(retired))
    repository = _repository_of(target)
    where = target.relative_to(repository) if repository else target
    print("\nnext, commit it in the website's repository:")
    print(f"  cd {repository or '<website repository>'} && git add {where}")
    print('  git commit -m "feat: publish the htmail preset feed"')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", type=Path,
                        help="the directory the site serves at "
                             "/htmail/presets/")
    parser.add_argument("--source", type=Path, default=REPO_ROOT / "feed",
                        help="the pack to publish (default: feed/)")
    parser.add_argument("--art", type=Path, metavar="DIR",
                        help="a folder of pictures to copy into the target's "
                             "art/ (only those presets use)")
    parser.add_argument("--skip-previews", action="store_true",
                        help="do not render previews (for tests)")
    args = parser.parse_args()

    target, source = args.target, args.source
    if not target.is_dir():
        raise SystemExit(f"error: {target} does not exist or is not a "
                         "directory; create it in the website first")
    if target.resolve().is_relative_to(REPO_ROOT):
        raise SystemExit(f"error: {target} is inside the htmail repository; "
                         "the target is the website's directory")
    if not source.is_dir():
        raise SystemExit(f"error: {source} is not a directory")
    if args.art is not None and not args.art.is_dir():
        raise SystemExit(f"error: {args.art} is not a directory")

    try:
        manifest, files = load_pack(source)
        check_published(target, manifest, source)
        documents = documents_of(manifest, files)
        pictures, new_pictures = load_art(documents, args.art, target)
        files = {**files, **{f"{feed_art.FOLDER}/{name}": pictures[name]
                             for name in new_pictures}}
        if not args.skip_previews:
            files = {**files,
                     **render_previews(manifest, documents, pictures)}
    except Refused as exc:
        print(f"error: {exc}", file=sys.stderr)
        print("nothing was written", file=sys.stderr)
        raise SystemExit(1) from None

    in_use = {f"{feed_art.FOLDER}/{name}" for name in pictures}
    stale = leftovers(target, set(files) | in_use, args.skip_previews)
    try:
        write(target, files)
    except Stopped as exc:
        print(f"error: {exc}", file=sys.stderr)
        print("the website still has the presets it had. Pictures may have "
              "been added, which changes nothing by itself", file=sys.stderr)
        raise SystemExit(1) from None
    _report(target, manifest, pictures, new_pictures, stale,
            args.skip_previews)


if __name__ == "__main__":
    main()
