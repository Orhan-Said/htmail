/* The preset feed: checking for updates and installing them.

   The app makes no request here until the user asks for one. Once they have
   installed something, boot() checks quietly at most once a day. */

const feedState = { available: [], url: "", autoCheck: true,
                    everInstalled: false, lastChecked: 0,
                    shouldCheck: false,
                    // What the person ticked, unticked, opened or closed.
                    // Kept apart from the list, which is redrawn.
                    choices: new Map(), groups: openGroups(),
                    seen: new Set(),    // ids that Get more has shown
                    installing: false,
                    filter: null /* set by wireFeed */ };

function feedSetStatus(message, kind = "") {
  const el = document.getElementById("feed-status");
  el.textContent = message;
  el.className = kind ? `status is-${kind}` : "status";
}

/* The feed has far more than anybody installs. What they have looked at and
   left is not news, so it is remembered here and not announced again. */
const FEED_SEEN_KEY = "htmail-feed-seen";

function readFeedSeen() {
  try {
    const ids = JSON.parse(localStorage.getItem(FEED_SEEN_KEY));
    return new Set(Array.isArray(ids) ? ids : []);
  } catch (err) {
    return new Set();
  }
}

function noteFeedSeen() {
  feedState.seen = new Set(
    [...feedState.seen, ...feedState.available.map((e) => e.id)]);
  try {
    localStorage.setItem(FEED_SEEN_KEY, JSON.stringify([...feedState.seen]));
  } catch (err) {
    // Private browsing. It is remembered until the page is closed.
  }
  renderFeedBanner();
}

function renderFeedBanner() {
  const banner = document.getElementById("feed-banner");
  const updates = feedState.available.filter((e) => e.kind === "update").length;
  const fresh = feedState.available.filter(
    (e) => e.kind !== "update" && !feedState.seen.has(e.id)).length;
  banner.hidden = updates + fresh === 0;
  if (banner.hidden) return;
  const parts = [];
  if (updates) parts.push(`${updates} update${updates === 1 ? "" : "s"}`);
  if (fresh) parts.push(`${fresh} new`);
  document.getElementById("feed-banner-text").textContent =
    `${parts.join(", ")} available`;
}

/* An update is something the person already chose to have, so it starts
   ticked. A new preset is only installed if they pick it. */
function isFeedTicked(entry) {
  return feedState.choices.get(entry.id) ?? entry.kind === "update";
}

function chooseFeed(entries, ticked) {
  feedState.choices = new Map(
    [...feedState.choices, ...entries.map((e) => [e.id, ticked])]);
  showFeedChoices();
}

function showFeedChoices() {
  const chosen = new Set(
    feedState.available.filter(isFeedTicked).map((e) => e.id));
  const list = document.getElementById("feed-list");
  for (const box of list.querySelectorAll(".feed-row input")) {
    box.checked = chosen.has(box.value);
  }
  for (const group of list.querySelectorAll(".feed-group")) {
    const total = group.querySelectorAll(".feed-row input").length;
    const on = group.querySelectorAll(".feed-row input:checked").length;
    const all = group.querySelector(".feed-group-all");
    all.checked = on === total;
    all.indeterminate = on > 0 && on < total;
    group.querySelector(".occasion-count").textContent = on
      ? `${on} of ${total} selected`
      : `${total} preset${total === 1 ? "" : "s"}`;
  }
  document.getElementById("feed-install").textContent = chosen.size
    ? `Install selected (${chosen.size})` : "Install selected";
  const unseen = chosen.size
    - list.querySelectorAll(".feed-row input:checked").length;
  const note = document.getElementById("feed-hidden");
  note.hidden = !unseen;
  note.textContent = unseen === 1
    ? "1 selected preset is hidden by the filter."
    : `${unseen} selected presets are hidden by the filter.`;
}

function feedTag(text, isNew) {
  const tag = document.createElement("span");
  tag.className = isNew ? "feed-tag is-new" : "feed-tag";
  tag.textContent = text;
  return tag;
}

function feedRow(entry, label) {
  const row = document.createElement("label");
  row.className = "feed-row";

  const tick = document.createElement("input");
  tick.type = "checkbox";
  tick.value = entry.id;
  tick.addEventListener("change", () => chooseFeed([entry], tick.checked));

  const body = document.createElement("div");
  body.className = "feed-row-body";
  const name = document.createElement("div");
  name.className = "feed-row-name";
  name.textContent = label;
  const desc = document.createElement("div");
  desc.className = "feed-row-desc";
  desc.textContent = entry.description || "";
  body.append(name, desc);

  row.append(tick, body, entry.kind === "new"
    ? feedTag("new", true)
    : feedTag(`r${entry.installed_revision} → r${entry.revision}`, false));
  // Beside the label, not in it: a label may hold one control.
  const item = document.createElement("div");
  item.className = "feed-item";
  item.append(row, starButton(entry, `remote:${entry.id}`));
  return item;
}

function feedGroup({ occasion, entries }) {
  const group = document.createElement("div");
  group.className = "feed-group";

  const all = document.createElement("input");
  all.type = "checkbox";
  all.className = "feed-group-all";
  all.setAttribute("aria-label", `Select all ${occasion} presets`);
  all.addEventListener("change", () => chooseFeed(entries, all.checked));

  const filtering = feedState.filter.isOn();
  const details = occasionDetails({
    occasion,
    count: "",
    open: feedState.groups.isOpen(occasion, filtering, false),
    onToggle: (open) => feedState.groups.set(occasion, filtering, open),
    rows: entries.map((e) => feedRow(e, splitOccasion(e.name).label)),
  });

  // An update is ticked, so say one is in here while the group is closed.
  const updates = entries.filter((e) => e.kind === "update").length;
  if (updates) {
    details.querySelector(".occasion-name").after(
      feedTag(`${updates} update${updates === 1 ? "" : "s"}`, false));
  }

  group.append(all, details);
  return group;
}

function renderFeedList() {
  const list = document.getElementById("feed-list");
  list.textContent = "";
  feedState.filter.show(feedState.available.length > 0);
  const shown = feedState.filter.narrow(feedState.available);

  if (!feedState.available.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = feedState.lastChecked
      ? "Everything is up to date."
      : "Check now to see what is available.";
    list.append(empty);
  } else if (!shown.length) {
    list.append(nothingFound(feedState.filter));
  }
  list.append(...byOccasion(shown).map((group) =>
    (group.occasion === null
      ? feedRow(group.entries[0], group.entries[0].name)
      : feedGroup(group))));
  showFeedChoices();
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
  if (document.getElementById("feed-dialog").open) noteFeedSeen();
  else renderFeedBanner();
  renderFeedList();
  const auto = document.getElementById("feed-auto");
  if (auto) auto.checked = feedState.autoCheck;
  const source = document.getElementById("feed-source");
  if (source && feedState.url) source.textContent = `Source: ${feedState.url}`;
}

async function loadFeedStatus() {
  applyFeedState(await askWithMarks("/api/feed"));
}

async function checkFeed({ quiet = false } = {}) {
  if (!quiet) feedSetStatus("Checking...");
  try {
    const before = marking;
    await before;
    const result = await api("/api/feed/check", { method: "POST" });
    feedState.lastChecked = Date.now() / 1000;
    // As in askWithMarks, but without going to the feed a second time.
    applyFeedState(marking === before
      ? result : await askWithMarks("/api/feed"));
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
  if (feedState.installing) return;
  const ids = feedState.available.filter(isFeedTicked).map((e) => e.id);
  if (!ids.length) {
    feedSetStatus("Nothing selected. Tick the presets you want.", "error");
    return;
  }
  feedSetStatus(`Installing ${ids.length}...`);
  // Not by disabling the button: that would take the focus from it.
  feedState.installing = true;
  try {
    const result = await api("/api/feed/install", {
      method: "POST",
      body: JSON.stringify({ ids }),
    });
    feedSetStatus(`Installed ${result.installed.length}`, "good");
    // Chosen and done: if one is offered again, it starts from the default.
    feedState.choices = new Map(
      [...feedState.choices].filter(([id]) => !ids.includes(id)));
    await loadPresetList();
    await loadFeedStatus();
  } catch (err) {
    feedSetStatus(err.message, "error");
  } finally {
    feedState.installing = false;
  }
}

function wireFeed() {
  const dialog = document.getElementById("feed-dialog");
  feedState.seen = readFeedSeen();
  feedState.filter = createFilterBar({
    host: document.getElementById("feed-filter"),
    panelHost: document.getElementById("feed-main"),
    onChange: () => {
      feedState.groups.filterChanged();
      renderFeedList();
      document.getElementById("feed-list").scrollTop = 0;
    },
  });
  const open = async () => {
    dialog.showModal();
    noteFeedSeen();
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
