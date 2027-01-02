# htmail

Compose and send HTML email from reusable presets, without writing HTML.

htmail is a small local web app. It runs on your machine, talks to your own
SMTP account, and never sends anything you have not looked at first. Pick a
preset, edit the heading, body and footer, add or remove elements, watch the
preview, send.

![The htmail composer](https://raw.githubusercontent.com/Orhan-Said/htmail/main/docs/screenshot.png)

<details>
<summary>Dark mode</summary>

![The same composer in dark mode](https://raw.githubusercontent.com/Orhan-Said/htmail/main/docs/screenshot-dark.png)

</details>

## Quickstart

```bash
pipx install htmail
htmail
```

That opens `http://127.0.0.1:8000`. Add an account, pick a preset, and send.
`pip install htmail` inside a virtual environment works too.

Python 3.11 or newer, and Flask is the only required dependency. On macOS the
built-in `python3` is usually 3.9, so if the install complains about the Python
version, tell pipx to use a newer one:

```bash
pipx install --python python3.12 htmail
```

From a checkout, `pip install .` installs it, and `python -m htmail.app` runs
it without installing anything into your path.

## What it does

**Nineteen built-in presets.** Ten cover distinct shapes rather than distinct
topics -- the point is to teach the element vocabulary, not to hand you copy.

| Preset | The shape it teaches |
|--------|----------------------|
| Cold outreach | plain, text-heavy, one link; deliberately un-designed |
| Follow-up / reply | short, quotes the prior message, threads correctly |
| Announcement | heading, hero image, one large call to action |
| Newsletter | sections split by dividers, unsubscribe in the footer |
| Product update | version heading over a bullet list of changes |
| Event invite | date and time callout, RSVP button, location link |
| Receipt / confirmation | structured detail lines, small print heavy |
| Intro / networking | two paragraphs, signature, social links |
| Portfolio / work sample | images carrying the argument, one CTA |
| Plain transactional | almost no styling, maximum deliverability |

The other nine are illustrated, one each for Christmas, New Year, Chinese New
Year, Nowruz, Halloween, a birthday, a wedding, a graduation and an open house.
They are samples from a set of 174; the others are downloads.

**Twelve elements**, available in every preset: heading, paragraph, button,
image, divider, list, quote, signature, social links, spacer, link row, and
small print. Add, remove, and reorder them in any of the three zones. A preset
is a theme plus a starting set of elements, so anything you build can be saved
as your own preset and reused.

**Correct email HTML.** Every element renders as table-based markup with inline
styles, which is what mail clients actually need. No CSS inliner in the
pipeline to silently rewrite your markup.

**A plain-text alternative that cannot drift**, because it is generated from
the same document tree as the HTML rather than maintained alongside it.

**Threading that works.** To reply into an existing thread, paste the parent's
`Message-ID` into *In reply to* and, if it had one, its `References` header
into *References*. htmail sends the whole chain with the parent appended, as
RFC 5322 describes, and warns you when the subject is missing its `Re:` prefix.
Every message gets a `Date` and a `Message-ID` on your sending domain (an
internationalised domain is written in its ASCII `xn--` form), and the status
line shows that id after sending, so the next reply can name it. Prior
two-way engagement is the strongest positive signal a spam filter has, so this
matters more than it looks.

**Message details**, showing the message exactly as it will go over the wire:
every header including the MIME ones, the nested part tree, the recipients, and
the byte size as sent. Bcc is listed separately, because it is delivered but
never written into the headers. The bytes are the ones Send transmits; only the
`Date` is stamped again at the moment of sending. If the account's address
changes in between, Send gets a new `Message-ID` rather than reuse the one
shown for the old address.

**A preview you can trust.** Send waits until the preview has caught up with
your last edit and finished loading, so nothing goes out that you have not seen
on screen. If the preview cannot be updated, or takes longer than 15 seconds,
Send stops and says why instead of sending.

**More presets on demand.** Those nineteen ship with the app. **Get more** has
the rest, grouped by occasion: holidays from New Year to Christmas, birthdays,
weddings, anniversaries, new babies, school events and real estate. Nothing is
downloaded until you ask for it, and the feed can grow without a new release.
Every downloaded file is checked against a mandatory SHA-256 in the manifest
and validated as a document -- including the links inside its text -- before
it touches disk. The presets on offer are listed at
[orhansaid.com/htmail](https://orhansaid.com/htmail), and their source is
[`feed/`](https://github.com/Orhan-Said/htmail/tree/main/feed). See
[the feed format](https://github.com/Orhan-Said/htmail/blob/main/docs/feed.md)
if you want to host your own.

**Search, filters and favorites**, in the preset list and in Get more. Type
part of a name, or filter by occasion, kind of email, audience, picture, style
and color. Star the presets you use most to keep them at the top, and add tags
of your own to any preset you have. Favorites and tags are kept in
`~/.htmail/preset_marks.json`, never in the preset files.

**Light and dark**, following your system setting, with an override in the
corner if you want to pin it. The interface goes dark; the email preview does
not. Darkening the preview would make it stop showing what recipients actually
receive, which is the one thing it exists to do.

## Text you write

Paragraphs, quotes, list items and small print take three constructs and
nothing else:

```
**bold**    *italic*    [label](https://example.com)
```

No rich-text editor, no pasted markup from a word processor. Everything is
escaped before that pass, and links are restricted to `https` and `mailto`, so
a pasted `javascript:` URL is rejected with an explanation rather than quietly
shipped.

## Accounts and passwords

Accounts are managed in the app. Quick-fill knows iCloud, Gmail, Fastmail,
Outlook, Resend and Zoho; anything else works via Custom. Settings live in
`~/.htmail/accounts.json`.

Zoho has two entries. Zoho fills in `smtp.zoho.com`, for personal and free
accounts. Zoho (custom domain) fills in `smtppro.zoho.com`, for paid accounts
on your own domain. Both are Zoho's US servers. If your account is hosted in
another region, change the host to that region's server, such as
`smtp.zoho.eu`. Zoho Mail lists the right server for your account in its
settings, under Server Configuration Details.

Each account connects with STARTTLS (usually port 587) or SSL/TLS (usually
465). A third setting, no encryption, sends the password in the clear, so it is
only accepted for a server on this machine, such as a local test inbox.

Passwords are stored in your operating system's keychain when the `keyring`
package is available:

```bash
pipx install "htmail[keyring]"
```

An existing pipx install takes it with `pipx inject htmail keyring`.

Without it they are written to `~/.htmail/accounts.json`, which is created
mode 0600, and the app tells you so with a banner. Installing `keyring` and
re-saving the account moves the password into the keychain. If the keychain is
locked or refuses the password, it goes to that same file for the time being,
the app says so, and it moves into the keychain once the keychain opens. The
same happens with keyring's null backend (`keyring --disable`), which accepts
a password and keeps nothing: every keychain write is read back before the
file copy is dropped. Each password you store gets a keychain entry of its
own, named `<account id>:<random suffix>` under the service `htmail`, and the
entry for the password it replaced is deleted. Entries named by the account id
alone come from earlier versions; they are still read, and replaced the next
time you store a password.

Pointing an account at a different server or username forgets its password,
so the old server's password is never sent to the new one. Enter the password
again in the same save.

The app and the MCP server can run at the same time. They take turns on
`accounts.json`, so a save in one is never lost to a save in the other, and a
send always uses one saved version of the account. If one of them keeps the
file locked for more than ten seconds, the other says the accounts file is
busy and asks you to try again, rather than waiting for good. Taking turns
relies on file locks, so keep `~/.htmail` (or `HTMAIL_HOME`) on a local disk;
a network share may not honour them. If an account was saved in one of them
after you opened it in the other, or while you were storing its password, your
save is refused with a message asking you to reload and try again, so an older
password or older settings never replace newer ones. Deleting an account that
was changed since you opened it is refused the same way. The local API behind
the app (`POST /api/accounts`, `DELETE /api/accounts/<id>`) refuses any edit or
delete that does not say which revision of the account it was made from. A
keychain entry that could not be deleted, because the keychain was locked, is
deleted the next time the accounts are listed. One the keychain still refuses
after 20 tries is no longer retried; the accounts screen names it, under the
service `htmail`, so you can remove it in your keychain app (Keychain Access on
macOS). It holds a password no account uses.

If your account has two-factor authentication, you need an app-specific
password rather than your normal one. For iCloud that is
appleid.apple.com under Sign-In and Security, and you must sign in with your
primary Apple ID rather than an alias. For Zoho it is Zoho Accounts under
Security, App Passwords. htmail says this to you when authentication fails,
instead of showing you `535 5.7.8`.

## Using it from Claude (MCP)

htmail also runs as an MCP server, so Claude, or any MCP client, can draft and
send through it. It uses the same presets, accounts and keychain as the app.

```bash
claude mcp add htmail -- uvx --from "htmail[mcp,keyring]" htmail-mcp
```

For Claude Desktop or another client that reads a JSON config, the server is a
local stdio command:

```json
{ "mcpServers": { "htmail": { "command": "uvx", "args": ["--from", "htmail[mcp,keyring]", "htmail-mcp"] } } }
```

`uvx` fetches htmail with its MCP and keyring extras the first time and reuses
it after that. If you installed it with `pipx install "htmail[mcp,keyring]"`,
the command is plain `htmail-mcp`.

**Install keyring with both the server and the app, or with neither.** Both
read `~/.htmail/accounts.json`. A copy of htmail with `keyring` keeps
passwords in the keychain and moves there any it finds in the file. A copy
without it reads only the file. So if only one of them has `keyring`, the
other cannot see the passwords. The server then says no password is stored,
or the app stops finding them once you ask the server to send. The commands
above include `keyring`, as Accounts and passwords recommends for the app. If
your app runs without it, leave it out here too and use `htmail[mcp]`.

It offers eight tools: `list_presets` (all of them, or a search by words, tags
and favorites), `get_preset`, `list_elements` (every element and its fields),
`list_accounts`, `preview_email` (the plain text, plus an HTML file to open in
your browser), `message_details` (the message as it would go over the wire),
`save_preset`, and `send_email`.

**A Claude skill for these tools.** The repository's
[`skills/htmail`](https://github.com/Orhan-Said/htmail/tree/main/skills/htmail)
folder tells Claude how to set htmail up, build an email from a preset and
reply into a thread, and what to do about each error the tools return. The
package does not install it. For Claude Code, save it as a personal skill:

```bash
mkdir -p ~/.claude/skills/htmail
curl -fsSL -o ~/.claude/skills/htmail/SKILL.md https://raw.githubusercontent.com/Orhan-Said/htmail/main/skills/htmail/SKILL.md
```

**Every send asks you first.** `send_email` opens a confirmation form in your
MCP client. The form shows the sender, the recipients, the subject, the
account (its login, server and encryption), and every link and image address
in the email, listed in full. Below that is the whole plain-text version, with
a link to the HTML version. Nothing goes out unless you tick the box and
confirm. If the account or the message changes while the form is open, nothing
is sent until you confirm the new version.

The form also shows what you could not see. A hidden character appears as its
code, such as `[U+200B]`, and a long blank gap as its size, such as
`[2999 blank lines]`. A space, a line break or an invisible character in a
link can hide where it goes, and so can an `@` in front of the site's name.
htmail refuses such a link before the form opens.

The HTML version is a file in `~/.htmail/previews` that only you can read.
`preview_email` writes one as well, and each holds the whole email. Whenever
htmail writes one, it deletes those last written more than a week ago.

One confirmation sends at most one email. A client that sends the same answer
back again gets an error, not a second copy, whatever else it adds to the
request. If that send failed outright, nothing went out, so the same
confirmation can be tried again; if it may already have been delivered, it is
not sent again.

The form uses MCP elicitation. A client that does not support it cannot send
through htmail at all: the tool says so, and you can save the draft as a preset
and send it from the app.

**htmail cannot see who answers the form.** It trusts your MCP client to show
the form to you. A client that fills in forms by itself, or lets the model
answer them, could send without you. Use the MCP server only with a client
that puts these forms in front of you.

When a send partly fails, htmail says how. If the server turns some recipients
away, the result lists them, and everyone else has the email. If the
connection drops once the server has asked for the message, the error says it
may already have been delivered. It also names the Message-ID: pass it as
`message_id` if you send again, so a recipient's mail system can spot the
copy. The web app reports both cases the same way, and keeps that Message-ID
for the draft, so sending it again reuses it.

htmail records each Message-ID it hands out, with the account and address it
was made for, in `~/.htmail/message_ids.json` for 30 days. A supplied
Message-ID is used only from that same account and address, by the app or
the MCP server, and still works after either restarts. One htmail did not
make, or made for another account, is replaced by a new one in the app and
refused by the MCP server. Each account keeps its newest 10,000 Message-IDs.

Some things are left out on purpose. Accounts and passwords are managed only
in the app, so a password never passes through a model, and `list_accounts`
never returns one. A sender cannot be chosen except by picking an account.
`save_preset` will not overwrite an existing preset unless asked to. Images
must be `https:` URLs, and attachments are not supported through MCP.

## What it deliberately does not do

No mailing lists. No batch or bulk sending. No open tracking or click tracking.
No unsubscribe list management -- the small print element holds an unsubscribe
link, but the app does not process the resulting requests.

These are not missing features. htmail sends one considered email at a time,
and that is what keeps it small enough to trust.

## What it sends, and when

There is no telemetry. The app contains no analytics, no phone-home, no
identifiers.

It makes exactly one kind of outbound request that is not your own SMTP server:
fetching presets from the feed. That never happens until you press **Get more**
yourself. After you have installed something it re-checks at most once a day,
and there is a switch to stop even that. The request carries a standard
`User-Agent: htmail/<version>` and nothing else -- no install id, no account
details, no message content.

The preview is the other thing that can reach the network. When the email you
are composing has images hosted elsewhere, as most of the presets do, your
browser loads them from those hosts to show you the preview, the same way a
mail client does when it loads images. That request carries no referrer, and an
email with no remote images makes none.

The illustrated presets keep their pictures on orhansaid.com. An email you
make from one loads them from there, in your preview and again when somebody
opens it, so that site's request log sees those loads. To avoid that, host the
pictures yourself and change the address in each image block.

Whoever hosts a feed can see their own web server's access log, the same as any
website. The default feed is on orhansaid.com, which runs on Vercel, so its
request log is visible to htmail's maintainer and to Vercel. If that is not
acceptable to you, leave the feed and the illustrated presets alone:
everything else in htmail works with no network at all except the connection
to your mail server.

## Security

The server binds `127.0.0.1` only and refuses any request whose `Host` header
is not localhost, which is what actually defeats DNS rebinding -- a rebound
page keeps the attacker's hostname even though it has become same-origin.
Every `/api/` route requires a token generated fresh each run, reads included,
and mutating requests additionally require a matching `Origin`. The UI cannot
be framed (`X-Frame-Options: DENY` plus `frame-ancestors 'none'`), because a
page that can send mail is worth clickjacking. Preset names are restricted to a
slug pattern and resolved paths are confined to the presets directory. Uploads
are read from the browser, never from a server-side path supplied by the
client.

**What that token does not do.** It is delivered by the page itself, and the
page has to be readable or the browser could not load it. So any process that
can open a connection to the port can fetch `/`, read the token out of it, and
then call every API route -- including sending mail with your stored password.
The token stops hostile *web pages*, which cannot read a cross-origin response
or set a custom header without a preflight that fails. It does not stop a local
program, and no token served over the same channel could. Treat htmail the way
you would treat any other loopback developer server: do not leave it running on
a machine where you would not trust a logged-in stranger.

## Development

```bash
pip install -e ".[dev]"
pytest                                   # no browser needed
pytest --cov                             # coverage; CI fails below 80%
```

The browser tests for the composer UI are skipped unless Playwright is
present. To run them too:

```bash
pip install -e ".[dev,e2e]" && playwright install chromium
pytest                                   # adds the browser tests
pytest -m e2e                            # only the browser tests
```

CI runs the suite on Linux and macOS across Python 3.11, 3.12 and 3.13, runs
the browser tests on one of those jobs, and then installs the package for real,
starts the app, and checks that it serves its presets and that `htmail-mcp`
answers. That way the quickstart above is tested rather than asserted. A
release runs the same
check on the exact wheel it uploads; [docs/releasing.md](https://github.com/Orhan-Said/htmail/blob/main/docs/releasing.md)
describes how a release is made.

Rendering is server-side on purpose: the preview and the sent bytes come from
one function call on one document, so they cannot diverge. Golden fixtures in
`tests/goldens/` lock the byte-level output of every element type; if one
changes, review the diff and rerun with `--update-goldens` only if the change
was intended.

## Licence

MIT. See [LICENSE](https://github.com/Orhan-Said/htmail/blob/main/LICENSE).
