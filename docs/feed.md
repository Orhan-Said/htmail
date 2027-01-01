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
  art/                pictures the presets show, if you host them here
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
      "sha256": "15b50df9934b332d3ad6354244d894d211c8e8f142beca6876d72da2ff1100c3",
      "tags": ["offer", "business", "shop", "plain", "light", "gray"] }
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
| `tags` | optional. What people can filter by; see [Tags](#tags). |

`revision` is not the same as the `version` field inside a preset document.
That one is the document schema version and stays at `1`.

## Grouping by occasion

There is no field for a group. When a preset's name has a colon and a space
in it, the part before the first one is its occasion: `Christmas: Garland` is
listed as Garland, under Christmas. A name without one, such as
`Black Friday`, is listed on its own.

htmail 0.1.0 does not group presets. It shows every preset of the feed in one
list, under its whole name and already ticked, so pressing Install there
installs them all.

- **Get more** shows one closed group per occasion, in alphabetical order,
  with a tick box that selects or clears all of it. Updates start ticked. New
  presets start unticked, so nobody installs one they did not pick.
- **The preset list** groups downloaded presets the same way. Built-in
  presets and the person's own are listed by their full names.

Spell an occasion the same way every time, capitals included. `New year: Clock`
and `New Year: Cake` make two groups.

A preset can ship with the app and be in the feed too. Give both the same id,
name and revision: Get more then leaves it out, and offers it as an update
once the feed has a higher revision.

## Tags

Tags are what the filters in the app are made of. They live in `tags.toml`,
beside the presets, with one line for each:

```toml
black-friday = ["offer", "business", "shop", "plain", "light", "gray"]
christmas-garland = ["greeting", "business", "nature", "lights", "illustrated", "elegant", "dark", "green"]
```

`build_feed.py` copies them into the manifest. The file itself does not have to
be published. A feed without a `tags.toml` has no tags, and works.

The tags to choose from, which are listed once in `htmail/tags.py`:

| Group | Tags |
|-------|------|
| Type | `invitation`, `greeting`, `congratulations`, `thank-you`, `announcement`, `offer`, `newsletter`, `guide`, `reminder`, `notice`, `confirmation`, `letter`, `outreach`, `follow-up`, `receipt` |
| For | `personal`, `business`, `team`, `shop`, `restaurant`, `charity`, `community`, `school`, `kids`, `grown-ups` |
| Picture | `flowers`, `food`, `drinks`, `animals`, `nature`, `gifts`, `lights`, `buildings`, `objects` |
| Style | `illustrated`, `plain`, `elegant`, `playful` |
| Background | `dark`, `light` |
| Color | `red`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `brown`, `gray`, `white` |

Give every preset at least one tag from each group, or it vanishes as soon as
somebody filters by that group. Picture is the exception: a preset without one
has no Picture tag. Tag what the sample text is and who would send it, not
everything the preset could be turned into, so that a filter narrows the list.
Color is the color of the background. The occasion is a filter too, but needs
no tag: it comes from the name.

Once `tags.toml` exists it has to be complete. `build_feed.py` refuses

- a preset with no line, or with no tags on it,
- a line for a preset that is not there,
- a tag that is not in the table, which is how typos are caught, and
- the same tag twice, or more than 16 tags, on one preset.

**Tags are not part of a preset file.** htmail 0.1.0 refuses a file with a field
it does not know, so a `tags` field would make a preset impossible to install
there. It ignores fields it does not know in the manifest. This also means that
changing a tag needs no new revision: run `build_feed.py` and publish the
manifest. People get the new tags the next time their app checks for presets.

That holds for presets people downloaded. A preset that ships with the app
takes its tags from its own file in `htmail/presets/`, which may have a `tags`
field, and the feed does not change them. People get those with the next
release of htmail, so change a preset that is in both places in both.

An app never refuses a feed over its tags. It drops what is not a tag, keeps at
most 16 for each preset, and lists a tag it does not know, from a feed newer
than itself, under More.

## Generating it

Do not write the manifest by hand. Digests are mandatory, and computing them
manually is the step that gets skipped once and breaks the feed for everyone:

```bash
python tools/build_feed.py /path/to/presets
```

It reads every `*.json` in the directory, lifts `name` and `description` out
of each preset, adds its tags, carries revisions forward, and writes
`index.json` with a digest per entry.

Bumping a revision is the one thing it will not decide for you, because only
you know whether an edit is worth re-downloading. Fixing a typo probably is
not; rewriting the copy probably is.

```bash
python tools/build_feed.py /path/to/presets --bump    # raise changed presets
python tools/build_feed.py /path/to/presets --check   # CI: fail on drift
```

`--check` writes nothing and exits non-zero if any digest or tag is stale,
which makes it a useful last step before you upload.

## Publishing the default feed

The pack in `feed/` is checked by the test suite exactly as a client checks
it, so a preset a client would refuse fails CI. To add or change one:

1. Add or edit the preset file in `feed/`, and its line in `feed/tags.toml`.
2. Run `python tools/build_feed.py feed`, with `--bump` if people who already
   installed it should get the edit.
3. Merge that through a pull request.
4. From `main`, publish into the website's checkout:

   ```bash
   python tools/publish_feed.py ../portfolio/public/htmail/presets
   ```

   If the presets show new pictures, add `--art` and the folder they are in
   ([Artwork](#artwork)).

5. Commit what it wrote in the website's repository, as it tells you, and
   merge that pull request. The site deploys it.

`publish_feed.py` checks the pack again, then compares it with what is already
published there. It refuses a revision that goes down, and an edit that keeps
a revision already published: clients only download a higher revision, so
neither would ever reach people who installed the preset. It renders a preview
of each preset into `previews/` (Playwright's Chromium, with scripts and
network off, and the feed's own pictures read from disk). It writes what leads
to a file after that file: the pictures first, then the presets and the
previews, then `previews/previews.json`, and the manifest last. It never
deletes a file and never runs git.

### Artwork

A preset shows a picture through an ordinary image block, and the URL can lead
anywhere. The default feed's own pictures are at
`https://orhansaid.com/htmail/presets/art/<file>.png`. They live only in the
website's repository, never in this one.

```bash
python tools/publish_feed.py ../portfolio/public/htmail/presets --art ~/artwork
```

`--art` names a folder of pictures. The ones presets use are copied into
`art/` on the website, before the presets and the manifest, and the rest are
ignored. A picture that is already published does not have to be in the
folder.

Nothing is written if a preset uses a picture from `art/` that

- is neither in the folder nor already published,
- is not a whole PNG file: the script unpacks each one and counts its rows,
  because a file can have all its checksums right and hold no picture,
- has a name that differs only in capitals from one already published, which
  a Mac would write over it, or
- has a URL that is anything but that address and a plain filename in lower
  case: no folders, no `?v=2`.

**A published picture never changes.** Email that people have already received
points at it, so a new drawing under the old name would change what is in
their inbox. `publish_feed.py` refuses a folder that holds a different picture
under a published name, and never writes over a picture, even if two people
publish at the same moment. Give the new one a new name, point the preset at it
and bump the preset's revision. For the same reason, keep pictures that no
preset uses any more. The script lists them and leaves them alone.

Pictures hosted anywhere else are not checked, and a preview shows them as
missing.

The presets that ship with the app show these pictures too. They have to be
online before a release, and the release stops if one is not:
`tools/check_pictures.py` looks each of them up
([Each release](releasing.md#each-release)).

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
at most, and only while "Check for new presets automatically" is on. The app
looks at both again at the moment of the check, so a page left open does not
make one after the switch went off in another window.

The switch is kept in `~/.htmail/feed_settings.json`, apart from the rest in
`feed.json`. htmail 0.1.0 can write over `feed.json` while it runs beside a
newer version, and would turn the switch back on.
