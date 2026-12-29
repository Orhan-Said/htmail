# Preset feed

htmail can pull extra presets from a URL, so the catalogue can grow without
shipping a new version of the app. The default endpoint is set in
`htmail/config.py`; `HTMAIL_PRESET_FEED` overrides it.

The default feed is the pack in [`feed/`](../feed/), served from
https://orhansaid.com/htmail/presets/ and listed with previews at
https://orhansaid.com/htmail. It doubles as a working example of what to host.

## Layout

```
/htmail/presets/
  index.json          the manifest
  newsletter.json     a preset document
  black-friday.json   another one
```

## The manifest

```json
{
  "schema": 1,
  "updated": "2026-08-20",
  "presets": [
    { "id": "black-friday", "name": "Black Friday", "revision": 1,
      "description": "One offer, one day, no urgency theatre.",
      "file": "black-friday.json",
      "sha256": "15b50df9934b332d3ad6354244d894d211c8e8f142beca6876d72da2ff1100c3" }
  ]
}
```

| Field | Meaning |
|-------|---------|
| `id` | lowercase slug, `a-z0-9-` only. Becomes the filename on disk. |
| `revision` | integer. **Bump it when you edit a preset** — this is the entire update mechanism. |
| `name`, `description` | shown in the picker |
| `file` | plain filename beside the manifest. No paths. |
| `sha256` | required. Digest of the preset file. |

`revision` is not the same as the `version` field inside a preset document.
That one is the document schema version and stays at `1`.

## Generating it

Do not write the manifest by hand. Digests are mandatory, and computing them
manually is the step that gets skipped once and breaks the feed for everyone:

```bash
python tools/build_feed.py /path/to/presets
```

It reads every `*.json` in the directory, lifts `name` and `description` out
of each preset, carries revisions forward, and writes `index.json` with a
digest per entry.

Bumping a revision is the one thing it will not decide for you, because only
you know whether an edit is worth re-downloading. Fixing a typo probably is
not; rewriting the copy probably is.

```bash
python tools/build_feed.py /path/to/presets --bump    # raise changed presets
python tools/build_feed.py /path/to/presets --check   # CI: fail on drift
```

`--check` writes nothing and exits non-zero if any digest is stale, which
makes it a useful last step before you upload.

## Publishing the default feed

The pack in `feed/` is checked by the test suite exactly as a client checks
it, so a preset a client would refuse fails CI. To add or change one:

1. Add or edit the preset file in `feed/`.
2. Run `python tools/build_feed.py feed`, with `--bump` if people who already
   installed it should get the edit.
3. Merge that through a pull request.
4. From `main`, publish into the website's checkout:

   ```bash
   python tools/publish_feed.py ../portfolio/public/htmail/presets
   ```

5. Commit what it wrote in the website's repository, as it tells you, and
   merge that pull request. The site deploys it.

`publish_feed.py` checks the pack again, then compares it with what is already
published there. It refuses a revision that goes down, and an edit that keeps
a revision already published: clients only download a higher revision, so
neither would ever reach people who installed the preset. It renders a preview
of each preset into `previews/` (Playwright's Chromium, with scripts and
network off), writes the manifest last, never deletes a file and never runs
git.

## What the digest does and does not protect

It is verified on every download, with no path that skips it. A file that does
not match what the manifest advertises is refused and never written to disk.

That catches a stale CDN edge, a partial upload, cache poisoning between the
manifest fetch and the preset fetch, and a host serving something you did not
publish.

It does **not** protect against a rewritten manifest. The manifest is the trust
root and arrives over the same HTTPS connection, so anyone able to change the
file could change the digest beside it. Transport security is what protects
that, which is why plain HTTP is refused outright.

## A preset file

Exactly what "Save as preset" produces, minus the catalogue metadata: a
document with `version`, `subject`, `theme`, `header`, `body`, `footer`. The
simplest way to author one is to build it in the app, save it as a preset, and
copy the file out of `~/.htmail/presets/`.

Every field is validated on download. Unknown block types are rejected, and
links are restricted to `https` and `mailto` — a `javascript:` URL in a hosted
preset will be refused by the client and never written to disk.

## Serving it

Any static host. Requirements:

- **HTTPS, end to end.** Plain HTTP is refused. So is a redirect that leaves
  https: the client is built with no handler for http, ftp, file or data, it
  rejects any redirect target that is not https, and it checks the final URL
  after the fetch.
- Manifest and each preset must be under 256KB; one install is capped at 5MB.
- `Content-Type` is not checked, but valid JSON is.

## Download stats

There is no telemetry in the app. Each preset is fetched as its own path, so
your access log already records which presets people take and when:

```
GET /htmail/presets/index.json        -> a check for updates
GET /htmail/presets/black-friday.json -> an actual install
```

Requests carry `User-Agent: htmail/<version>`, so you can segment by app
version. Counting installs is `grep` over your log:

```bash
awk '$7 ~ /^\/htmail\/presets\/.*\.json$/ && $7 !~ /index\.json$/ {print $7}' access.log \
  | sort | uniq -c | sort -rn
```

## When the app calls you

Never before the user has installed something. After that, once every 24 hours
at most, and only while "Check for new presets automatically" is on.
