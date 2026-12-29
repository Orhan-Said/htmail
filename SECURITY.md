# Security policy

htmail stores SMTP passwords and sends mail as you, so a flaw in it can cost
someone their mail account. Reports are welcome and taken seriously.

## Reporting a vulnerability

Please report privately, not in a public issue: open the repository's
**Security** tab and choose **Report a vulnerability**. Include the htmail
version or commit, your operating system and Python version, and the steps
that show the problem.

I try to reply within a week. htmail is maintained by one person, so a reply
can sometimes take longer. Once a fix is out, the advisory credits you unless
you ask not to be named.

## Supported versions

htmail has no tagged releases yet. Fixes land on `main`, so install from
there.

## What is in scope

Anything that breaks the guarantees described under
[Security](README.md#security) and [Accounts and passwords](README.md#accounts-and-passwords)
in the README. For example:

- a web page, or a request that is not from localhost, that can read from or
  act on a running htmail;
- a stored password that can be read, or used to log in to a server other
  than the one it was saved for;
- a preset, from a file or the feed, that runs script or escapes the email it
  renders;
- a feed or preset path that writes outside htmail's own directories.

## What is out of scope

- Another program running on the same machine as htmail. The README explains
  why the per-run token cannot stop a local process: treat htmail like any
  other loopback developer server.
- What a mail server or mail client does with a message htmail sent correctly.
- Weaknesses in the OS keychain or in the `keyring` package themselves.
