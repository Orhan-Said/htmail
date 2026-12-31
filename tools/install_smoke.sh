#!/usr/bin/env bash
# Install htmail for real and check that it works from outside the checkout.
#
#     tools/install_smoke.sh .                      # the checkout
#     tools/install_smoke.sh dist/htmail-X-py3-none-any.whl
#     tools/install_smoke.sh dist/htmail-X.tar.gz
#
# $PYTHON picks the interpreter for the fresh venv (default python3).
#
# A real install, not an editable one, and run from a directory that is not
# the checkout. Editable installs leave every path inside the source tree, so
# they cannot tell whether the UI and the bundled presets actually ship -- and
# for a while they did not: a built wheel put them in share/htmail, where
# nothing looks, and served a 500 for the front page with an empty preset
# catalogue.
#
# tests.yml runs this on every push, and release.yml runs it on the exact
# wheel and sdist it is about to upload, so the checks cannot drift apart.
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "usage: $0 <project-dir-or-wheel>" >&2
  exit 2
fi

here="$(cd "$(dirname "$0")" && pwd)"
python="${PYTHON:-python3}"
work="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/htmail-smoke.XXXXXX")"
venv="$work/venv"
pid=""

cleanup() {
  if [ -n "$pid" ]; then
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

"$python" -m venv "$venv"
# From the caller's directory, so a relative path like "." means what the
# caller meant.
"$venv/bin/python" -m pip install --disable-pip-version-check "$1[mcp]"
cd "$work"

# A free port, not a fixed one: a server left over from an earlier run must
# not be the one that answers.
port="$("$venv/bin/python" -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')"
base="http://127.0.0.1:$port"

HTMAIL_HOME="$work/home" "$venv/bin/htmail" --no-browser --port "$port" &
pid=$!

started=""
for _ in $(seq 1 20); do
  if curl -sf -o /dev/null "$base/"; then
    started=1
    break
  fi
  if ! kill -0 "$pid" 2>/dev/null; then
    break
  fi
  sleep 0.5
done
if [ -z "$started" ]; then
  echo "htmail did not start" >&2
  exit 1
fi

# Reads are behind the session token too, so fetch it the way the browser
# does. Curling /api/presets bare returns 403, which an earlier version of
# this check quietly treated as a failure to start.
token="$(curl -sf "$base/" | sed -n 's/.*HTMAIL_TOKEN = "\([^"]*\)".*/\1/p')"
if [ -z "$token" ]; then
  echo "the front page carries no session token" >&2
  exit 1
fi

count="$(curl -sf -H "X-HTMail-Token: $token" "$base/api/presets" \
  | "$venv/bin/python" -c 'import json, sys
print(len(json.load(sys.stdin)["presets"]))')"
if [ "$count" != "19" ]; then
  echo "expected 19 built-in presets, got $count" >&2
  exit 1
fi

if ! curl -sf -o /dev/null "$base/static/app.js"; then
  echo "/static/app.js is not served" >&2
  exit 1
fi

# The installed htmail-mcp command, spoken to over stdio by a real MCP
# client, the way Claude Code or Claude Desktop would launch it.
HTMAIL_HOME="$work/mcp-home" "$venv/bin/python" "$here/mcp_smoke.py" \
  "$venv/bin/htmail-mcp"

echo "install smoke: ok"
