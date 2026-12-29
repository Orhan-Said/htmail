/* The preset feed: checking for updates and installing them.

   The app makes no request here until the user asks for one. Once they have
   installed something, boot() checks quietly at most once a day. */

const feedState = { available: [], url: "", autoCheck: true,
                    everInstalled: false, lastChecked: 0,
                    shouldCheck: false };

function feedSetStatus(message, kind = "") {
  const el = document.getElementById("feed-status");
  el.textContent = message;
  el.className = kind ? `status is-${kind}` : "status";
}

function renderFeedBanner() {
  const banner = document.getElementById("feed-banner");
  const count = feedState.available.length;
  banner.hidden = count === 0;
  if (!count) return;
  const updates = feedState.available.filter((e) => e.kind === "update").length;
  const fresh = count - updates;
  const parts = [];
  if (updates) parts.push(`${updates} update${updates === 1 ? "" : "s"}`);
  if (fresh) parts.push(`${fresh} new`);
  document.getElementById("feed-banner-text").textContent =
    `${parts.join(", ")} available`;
}

function renderFeedList() {
  const list = document.getElementById("feed-list");
  list.textContent = "";

  if (!feedState.available.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = feedState.lastChecked
      ? "Everything is up to date."
      : "Check now to see what is available.";
    list.append(empty);
    return;
  }

  for (const entry of feedState.available) {
    const row = document.createElement("label");
    row.className = "feed-row";

    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.value = entry.id;
    tick.checked = true;

    const body = document.createElement("div");
    body.className = "feed-row-body";
    const name = document.createElement("div");
    name.className = "feed-row-name";
    name.textContent = entry.name;
    const desc = document.createElement("div");
    desc.className = "feed-row-desc";
    desc.textContent = entry.description || "";
    body.append(name, desc);

    const tag = document.createElement("span");
    tag.className = entry.kind === "new" ? "feed-tag is-new" : "feed-tag";
    tag.textContent = entry.kind === "new"
      ? "new"
      : `r${entry.installed_revision} → r${entry.revision}`;

    row.append(tick, body, tag);
    list.append(row);
  }
}

function applyFeedState(data) {
  Object.assign(feedState, {
    available: data.available ?? feedState.available,
    url: data.url ?? feedState.url,
    autoCheck: data.auto_check ?? feedState.autoCheck,
    everInstalled: data.ever_installed ?? feedState.everInstalled,
    lastChecked: data.last_checked ?? feedState.lastChecked,
    shouldCheck: data.should_check ?? false,
  });
  renderFeedBanner();
  renderFeedList();
  const auto = document.getElementById("feed-auto");
  if (auto) auto.checked = feedState.autoCheck;
  const source = document.getElementById("feed-source");
  if (source && feedState.url) source.textContent = `Source: ${feedState.url}`;
}

async function loadFeedStatus() {
  applyFeedState(await api("/api/feed"));
}

async function checkFeed({ quiet = false } = {}) {
  if (!quiet) feedSetStatus("Checking...");
  try {
    const result = await api("/api/feed/check", { method: "POST" });
    feedState.lastChecked = Date.now() / 1000;
    applyFeedState(result);
    if (!quiet) {
      feedSetStatus(result.available.length
        ? `${result.available.length} available`
        : "Everything is up to date.", "good");
    }
  } catch (err) {
    // Offline is normal and must never interrupt the person composing.
    if (!quiet) feedSetStatus(err.message, "error");
  }
}

async function installSelected() {
  const ids = [...document.querySelectorAll("#feed-list input:checked")]
    .map((box) => box.value);
  if (!ids.length) {
    feedSetStatus("Nothing selected", "error");
    return;
  }
  feedSetStatus(`Installing ${ids.length}...`);
  try {
    const result = await api("/api/feed/install", {
      method: "POST",
      body: JSON.stringify({ ids }),
    });
    feedSetStatus(`Installed ${result.installed.length}`, "good");
    await loadPresetList();
    await loadFeedStatus();
  } catch (err) {
    feedSetStatus(err.message, "error");
  }
}

function wireFeed() {
  const dialog = document.getElementById("feed-dialog");
  const open = async () => {
    dialog.showModal();
    feedSetStatus("");
    // First visit has nothing cached, so look straight away rather than
    // showing an empty sheet with a button they have to find.
    if (!feedState.lastChecked) await checkFeed();
  };

  document.getElementById("feed-browse").addEventListener("click", open);
  document.getElementById("feed-open").addEventListener("click", open);
  document.getElementById("feed-check")
    .addEventListener("click", () => checkFeed());
  document.getElementById("feed-install")
    .addEventListener("click", installSelected);
  document.getElementById("feed-auto").addEventListener("change", async (e) => {
    await api("/api/feed/settings", {
      method: "POST",
      body: JSON.stringify({ auto_check: e.target.checked }),
    });
    feedState.autoCheck = e.target.checked;
  });
}

async function maybeAutoCheck() {
  // The server decides. Duplicating the rule here meant the tested Python
  // was dead code and the rule that actually ran had no tests at all.
  if (!feedState.shouldCheck) return;
  await checkFeed({ quiet: true });
}
