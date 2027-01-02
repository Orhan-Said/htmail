# Changelog

All notable changes to htmail are listed here. The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and htmail uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- A link or image address with a space, a line break or an invisible character
  in it is refused, in the app too. Write a space as `%20`. An `@` in front of
  the site's name, as in `https://example.com@other.example`, is refused as
  well. A preset you saved with such a link does not open until you correct the
  link in its file, in `~/.htmail/presets`.
- When `htmail-mcp` writes a preview file, it deletes those last written more
  than a week ago. Each holds a whole email, and they used to stay for good.

### Fixed

- "Send test to myself" also delivered the test to everyone in Cc and Bcc, in
  every version from 0.1.0. It now goes to the account's own address only.

### Security

- In 0.1.0 and 0.1.1, an email written by an AI model could make the
  confirmation form of `htmail-mcp` show something other than what was sent. A
  link could read as one site and open another, a subject could overwrite the
  To line in a terminal, and blank lines could push the end of an email out of
  sight. The form now shows a hidden character as its code, such as
  `[U+200B]`, and a long blank gap as its size, and such links are refused.

## [0.1.1] - 2027-01-01

### Added

- 174 illustrated presets in 16 groups: Christmas, New Year, Chinese New
  Year, Valentine's Day, Nowruz, Easter, Mother's Day, Fourth of July,
  Halloween, Thanksgiving, birthdays, weddings, anniversaries, new babies,
  school and real estate. Nine of them ship with the app. The other 165 are
  downloads, and appear in Get more once they are published on orhansaid.com.
  That takes no new version of htmail.
- A search box over the preset list and in Get more. It looks in names,
  occasions, descriptions and tags, and does not mind capitals or accents:
  "sekerbura" finds "Şəkərbura".
- Tags on presets, such as Invitation, Kids, Flowers or Dark, and filters
  made of them. Each choice shows how many presets it would leave.
- Favorites. The star beside a preset keeps it in a section at the top of the
  list, and works in Get more before the preset is downloaded.
- Tags of your own, on any preset in the list, to search and filter by.
- `list_presets` in `htmail-mcp` returns each preset's tags and whether it is
  a favorite, and can search, filter by tag and list only favorites. Called
  with nothing, it still lists every preset.
- `feed/tags.toml` gives the presets of a feed their tags. `build_feed.py`
  checks it and writes them into the manifest, so preset files stay readable
  by htmail 0.1.0.
- Presets from the feed are grouped by occasion, in Get more and in the
  preset list. The occasion is the part of the name before the colon, so
  "Christmas: Garland" is listed as Garland under Christmas.
- A tick box on each group in Get more selects or clears all of it, and the
  install button says how many presets are selected.
- `tools/publish_feed.py --art` publishes the pictures presets use, and
  previews show them. A picture that is missing, broken or different from the
  one already published under its name is refused.
- A release stops before it builds if a picture of a preset that ships with
  the app is not online. `tools/check_pictures.py` does the same by hand.

### Changed

- Some lists that 0.1.0 sent to the right people are now refused: a recipient
  without a domain (`bob`), text after `<address>`, a comment before an address
  or with another address in it, a backslash in quotes around a whole address,
  a backslash in quotes before the `@` that is not in front of a quote or
  another backslash (`"ann\@home"@example.com`), spaces around the `@`, `=?` in
  a name or an address, which can start a name in its encoded form
  (`=?utf-8?...?=`), and a group without its closing semicolon. A name with a
  comma, semicolon, colon or `@` in it needs quotes:
  `"Doe, John" <john@example.com>`.
- A pasted link is refused, also one without `https:`. Examples are
  `mailto:ann@example.com`, `sip:ann@example.com;`,
  `https://example.com/@ann.example` and `example.com/people/ann@example.org`.
  A group or an address that only looks like one needs quotes:
  `"IM": ann@example.com;` and `"ann.lee/office"@example.com`.
- Invisible characters that change the direction of text (U+202A to U+202E and
  U+2066 to U+2069) are refused in a list, because they can make an address
  read backwards. Names in Hebrew and Arabic work as before.
- An address over the limits that email sets is refused before anything is
  sent: one of more than 254 bytes, or with a domain that has a part longer
  than 63 characters or a hyphen at the start or end of one.
- A name that is an address has to be the address it stands next to.
  `Ann@example.com <ann@example.com>` went to the name in 0.1.0, and is now
  refused with the form that works:
  `"Ann@example.com" <ann@example.com>`.
- The members of a group such as `Team: ann@example.com, bob@example.com;` are
  listed one by one in the header, and the group's name is not sent. Mail
  programs could misread a long group and lose someone in a reply to all.
- New presets start unticked in Get more. Updates still start ticked.
- Get more, and the presets you downloaded, are listed by name.
- Checking for presets again keeps what you ticked in Get more.
- The notice about new presets counts only those you have not seen in Get
  more yet. Updates are always counted.
- A long preset list scrolls on its own, with Save and Get more always in
  view, instead of squeezing the Elements list.

### Fixed

- To, Cc and Bcc could lose, add or change a recipient and still be reported
  as sent. `a@x.com; b@x.com` went to the first address only,
  `Doe, John <j@x.com>` also went to `Doe`, and `"DOMAIN\bob"@example.com`
  went to `DOMAINbob@example.com`. htmail now sends to exactly the addresses
  typed, or refuses the list and says what to change. Reply-To follows the
  same rules.
- In Chrome the To field changed some addresses while they were typed:
  `ann@straße.de` became `ann@strasse.de`, which is another domain. It now
  keeps what is typed.
- On older versions of Python the message details showed a space inside a long
  name with non-ASCII characters in To, Cc or Reply-To, where the email had
  none.
- A Reply-To address with non-ASCII characters could be written in a form that
  mail programs cannot read, when every other address was plain ASCII.
- A long name with non-ASCII characters in To, Cc or Reply-To could arrive
  damaged when htmail ran on Python 3.12. htmail now writes these headers
  itself, in the same bytes on every version of Python.
- An address with stray dots, such as `a..b@example.com`, is sent as
  `"a..b"@example.com`, the only form of it that is valid in an email.
- A preset can be deleted from the keyboard. Delete was not a button, so it
  could only be clicked. When deleting fails, the app now says so.
- A name over 200 characters or a description over 1,000 in a feed is cut, so
  a hostile feed cannot fill the page with one.
- Switching off the automatic check for presets holds when a check is running
  at that moment, or while another htmail window or htmail 0.1.0 is open. If
  it cannot be saved, the switch goes back and the app says why.
- Installing presets from two windows at once no longer puts an older revision
  over a newer one. If an install fails halfway, every preset it touched is
  put back.
- When another htmail window is saving, the app says so and asks you to try
  again, instead of failing with an unexplained error.
- Get more offers a downloaded preset again as soon as you delete it.

## [0.1.0] - 2026-12-31

The first public release.

### Added

- A local web app for composing HTML email from presets, with a live preview
  and a send bar. Run it with `htmail`.
- Ten built-in presets, each teaching a different shape of email, and twelve
  elements you can add, remove and reorder in any preset. Anything you build
  can be saved as your own preset.
- Table-based email HTML with inline styles, and a plain-text part generated
  from the same document, so the two cannot drift apart.
- Light and dark mode for the app. The email preview stays as recipients see
  it.
- SMTP accounts with quick-fill for iCloud, Gmail, Fastmail, Outlook, Resend
  and Zoho, over STARTTLS or SSL/TLS on port 465. When sign-in fails, htmail
  says why in plain words, including when the account needs an app-specific
  password.
- Passwords stored in the system keychain when `keyring` is installed, with a
  keychain entry for each stored password, and a mode 0600 file otherwise.
- Replies that thread: the whole References chain is sent, and every message
  gets a `Date` and a `Message-ID` on your sending domain.
- Message details, showing every header, the MIME part tree, the recipients and
  the size exactly as the message will be sent.
- Send waits for the preview to show your latest edit, and stops instead of
  sending when the preview fails or falls behind.
- More presets from a feed on demand. htmail checks every file against the
  SHA-256 in the feed's manifest and validates it before saving it.
- `htmail-mcp`, an MCP server over the same presets and accounts, so Claude or
  another MCP client can draft and send. Every send asks you first in the
  client's own confirmation form, and one confirmation sends at most one email.
  It needs the `mcp` extra, and `keyring` too when the app keeps passwords in
  the keychain: `uvx --from "htmail[mcp,keyring]" htmail-mcp`.
- A Claude skill, `skills/htmail/SKILL.md`, that tells Claude how to set
  htmail up and use the MCP server's tools, including what to do after each
  error they return. The package does not install it; the README says how.
- Saving a preset never replaces one of the same name unless you ask it to.

### Security

- The server listens on `127.0.0.1` only and refuses requests whose `Host` is
  not localhost, which defeats DNS rebinding.
- Every API route, reads included, needs a token made fresh for each run, and
  changes also need a matching `Origin`. The app cannot be framed.
- Links in text you write are limited to `https` and `mailto`, and everything
  else is escaped.
- An account pointed at a different server or username forgets its password,
  so the old server's password is never sent to the new one.
- Saves from the app and the MCP server take turns on the accounts file, and a
  save made from an older copy of an account is refused instead of replacing
  newer settings or a newer password.
- Passwords never pass through the MCP server: accounts are managed only in
  the app, and `list_accounts` never returns a password.

[Unreleased]: https://github.com/Orhan-Said/htmail/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/Orhan-Said/htmail/releases/tag/v0.1.1
[0.1.0]: https://github.com/Orhan-Said/htmail/releases/tag/v0.1.0
