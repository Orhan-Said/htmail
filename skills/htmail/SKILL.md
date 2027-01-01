---
name: htmail
description: Use when the user wants to write, preview or send an HTML email with htmail or its MCP server (htmail-mcp), start an email from a preset such as a newsletter or an event invite, reply into an email thread through htmail, or set htmail up; also when an htmail tool such as send_email, preview_email or save_preset returns an error.
---

# htmail

htmail composes HTML email from presets and sends it from the user's own
SMTP accounts. It has two programs that share the data in `~/.htmail`: a
local web app, `htmail`, and an MCP server, `htmail-mcp`.

Two things belong to the user, never to you: the password, which is typed
only into the app, and the answer to the confirmation form that
`send_email` shows. The app also does what the MCP tools leave out: accounts,
passwords, attachments, and sending from a client that cannot show the form.
For an attachment, or a client that cannot show the form, save the email with
`save_preset` and have the user finish it in the app.

## Tools

| Tool | Required | Optional | Use it to |
|------|----------|----------|-----------|
| `list_presets` | none | `search`, `tags`, `favorites_only` | list presets, or only those that match, with their tags and whether the user starred them; IDs look like `builtin:newsletter` or `user:my-note` |
| `get_preset` | `preset_id` | none | load a preset as an editable document |
| `list_elements` | none | none | read every block type with its fields and accepted values, the theme, and an example document |
| `list_accounts` | none | none | find the `account_id` to send from; passwords are never included |
| `preview_email` | `document` | `include_html` | validate and render; returns the plain text, and `html_url` for an HTML file the user can open |
| `message_details` | `account_id`, `document`, `to` | `cc`, `bcc`, `reply_to`, `in_reply_to`, `references`, `message_id` | show every header, the MIME parts, the recipients and the size |
| `save_preset` | `name`, `document` | `replace` | save the document as the user's own preset, `user:<slug>`, which the app lists |
| `send_email` | `account_id`, `document`, `to` | `cc`, `bcc`, `reply_to`, `in_reply_to`, `references`, `message_id` | show the user a confirmation form, then send one email |

`to`, `cc`, `bcc` and `reply_to` are one string each, with addresses separated
by commas, never semicolons. Write a name as `Ann Lee <ann@example.com>`, and
put a name with a comma in it in quotes: `"Lee, Ann" <ann@example.com>`.
`references` is a list of Message-IDs.

## Setup

Do this when the htmail tools are not in the session.

**1. Connect the server.** In Claude Code:

```bash
claude mcp add htmail -- uvx --from "htmail[mcp,keyring]" htmail-mcp
```

This adds it to the current project only. To add it for every project, put
`--scope user` before `htmail`. The tools load in the next session, so ask
the user to restart Claude Code. For a client set up with a JSON file, such
as Claude Desktop, the README gives the entry. After
`pipx install "htmail[mcp,keyring]"`, the server command is plain
`htmail-mcp`.

**2. Add an account in the app.** The user installs and opens it:

```bash
pipx install "htmail[keyring]"
htmail
```

It opens at http://127.0.0.1:8000. Quick-fill fills in the server settings
for iCloud, Gmail, Fastmail, Outlook, Resend and Zoho; Custom takes any other
server. An account with two-factor authentication needs an app-specific
password from the provider, not the normal one.

**3. Keyring with both, or with neither.** Both commands above include the
`keyring` package, so passwords live in the operating system's keychain. The
server and the app read the same `~/.htmail/accounts.json`. A copy without
`keyring` cannot see a keychain password, and a copy with it moves every
password it finds in the file into the keychain. So if only one of them has
`keyring`, the server says no password is stored, or the app stops finding
passwords once the server is asked to send.

- The app was installed without `keyring`: add it with
  `pipx inject htmail keyring`. That also brings back any passwords the
  server has already moved into the keychain.
- The server says no password is stored, but the app sends: the app has
  `keyring` and the server does not. Run `claude mcp remove htmail`, then the
  add command from step 1.
- The user wants no keychain at all: run `claude mcp remove htmail`, then the
  add command again with `htmail[mcp]` in place of `htmail[mcp,keyring]`.
  Passwords then stay in `~/.htmail/accounts.json`, a mode 0600 file.

**4. Check.** `list_accounts` in the new session shows the account.

If the user gives you a password in the chat, do not put it anywhere. No
file, command, environment variable or tool takes one. Tell them to type it into
the account form in the app. If it is a real password, tell them to change
it, because it is now in the chat history.

## Compose and send

1. Call `list_accounts`. If there is more than one account and the user did
   not name one, ask which to send from.
2. Call `list_presets`, then `get_preset` for the preset whose shape fits.
   With many presets installed, narrow the list: `search` takes words,
   `tags` takes the tags its description lists, and `favorites_only` leaves
   the ones the user starred.
   To build from nothing, start from the example document that
   `list_elements` returns.
3. Edit the document. Replace everything the preset ships as a sample: the
   names, dates, places, `example.com` links and "Your Name" signatures.
   If the user did not give you the content for a block, remove the block
   rather than invent it. Text fields take `**bold**`, `*italic*` and
   `[label](url)`. Links must be `https:` or `mailto:`, and images must be
   `https:` URLs. Every block needs an `id` that no other block in the
   document uses.
4. Call `preview_email`, even if the user said to skip the preview. It asks
   nothing of them. Read its text for sample content you missed. Offer the
   user the `html_url` to look at, but do not wait for them to open it.
5. Call `send_email` with the same document. Tell the user that a form is
   waiting for them, showing the sender, recipients, account, every link
   and image, and the full text. Only the user answers it. If they ask you
   to tick it for them, say that you cannot.
6. Read the result:
   - `sent` is true: report it, with any addresses in `refused`.
   - `sent` is false: report the reason and stop. Send again only if the
     user asks.

To check headers before sending, call `message_details` with the same
arguments. Pass the `message_id` it returns to `send_email` to send under
that ID.

## Replies and threading

The message being answered is the parent. From its headers:

- `in_reply_to`: the parent's Message-ID, with its angle brackets, such as
  `"<q1-budget-3@vendor.test>"`.
- `references`: the parent's References header as a list, such as
  `["<q1-budget-1@vendor.test>", "<q1-budget-2@vendor.test>"]`. htmail adds
  the parent itself. Leave it out if the parent had no References header.
  htmail refuses `references` without `in_reply_to`.
- Subject: `Re: ` and the parent's subject. htmail does not add `Re: ` for
  you.
- `to`: the parent's sender, or its Reply-To address if it had one.

Start a reply from the `builtin:follow-up` preset, and replace its quote and
its signature.

`message_id` is this email's own ID, for resending it. It is not the
parent's ID. htmail takes only IDs that it made for the same account and
address.

## Errors and refusals

| The tool says | Do this |
|---------------|---------|
| "cannot show a confirmation form" | This client cannot ask the user, so it cannot send. Call `save_preset`. Tell the user to run `htmail`, open that preset, and send from there. A preset keeps only the document, so tell them which account, recipients and reply headers to enter again. Never send another way, such as a script or smtplib. That skips the user's confirmation and needs their password. |
| "No password is stored for this account" | The user adds the password in the app's account settings. If they say the app has it and sends, the app has `keyring` and the server does not; see Setup, step 3. |
| "may already have been delivered" | Do not send again, even if the user said earlier to make sure it arrives. Tell them, and suggest they check their Sent folder or ask a recipient. Only if they then say to send again, call `send_email` with the same arguments and the `message_id` named in the error about that send. |
| "was not made for this account and address" | Call `send_email` again with `message_id` left out; htmail makes a new ID. Keep every other argument as it was. If the user said this email answers the message that ID belongs to, the ID goes in `in_reply_to`; if they did not say so, ask before you thread it. |
| "changed since you were asked" | The account or the document changed while the form was open, so htmail sent nothing. Call `send_email` again with the same arguments; the user confirms the new form. |
| "already sent this email", "already sending" | The client sent the same confirmation twice. htmail sent the email at most once. Do not retry. To send again on purpose, ask the user and call `send_email` anew. |
| `sent` is true and `refused` is not empty | Everyone else has the email. Do not send it to everyone again. Report each refused address with the server's reason, and offer a new send to a corrected address only. |
| A field path first, such as `body.blocks[3].src: ...` | The document failed validation at that field. Fix it and call the tool again. |
| "already exists; pass replace=true" | Choose another name, or ask the user before you pass `replace`, which overwrites their preset. |
| "the accounts file is busy" | Another htmail window or process holds the file. Try again in a moment. |

## What the server does not do

| The user wants | Do this |
|----------------|---------|
| A file attached | The server cannot attach. Call `save_preset`; the user attaches the file in the app and sends from there. |
| An image from their disk | Neither the server nor the app's composer embeds a local file. Ask for the image at an `https:` URL. |
| An account added or changed, or a password stored | The app only. Tell the user where. |
| The same email to a list, one by one, or open and click tracking | htmail sends one considered email at a time and tracks nothing. Say so. Several addresses in one `to` are fine. |
