/* The preset list in the rail: favorites, the groups, and what can be done
   to one preset. */

const rail = {
  filter: null,                 // set by wirePresets
  groups: openGroups(),
  // The ids in the Favorites section. A star fills at once, but a row that
  // came or went up there would push the one under the pointer aside, so
  // the section waits until the pointer or the keyboard has moved on.
  favorites: [],
  pointerInside: false,
};

/* ---------- favorites and tags, as the server is told of them ---------- */

let marking = Promise.resolve();

/* One request at a time, so that quick presses arrive, and are answered, in
   the order they were made. */
function markInOrder(path, body) {
  const answer = marking.then(() => api(path, {
    method: "POST",
    body: JSON.stringify(body),
  }));
  marking = answer.catch(() => {});
  return answer;
}

/* What is being saved: {kept, waiting}, where kept is what the server last
   said it has, and waiting how many answers are still to come. */
const beingSaved = new Map();

/* Saves one value that may be changed again before the answer comes. The
   page shows what was asked for last. If that is refused, it goes back to
   what the server has, which an earlier press may have changed. */
async function saveInStep(key, { now, wanted, save, show, refused }) {
  const state = beingSaved.get(key) ?? { kept: now, waiting: 0 };
  beingSaved.set(key, state);
  state.waiting += 1;
  show(wanted);
  let failure = null;
  try {
    state.kept = await save(wanted);
  } catch (err) {
    failure = err;
  }
  state.waiting -= 1;
  if (state.waiting) return;
  beingSaved.delete(key);
  if (!failure) return;
  show(state.kept);
  refused(failure);
}

/* What the server says of the presets, once every mark made so far is in it.
   One made while the answer was on its way is on the page already, and the
   answer would take it off again, so then it is asked for once more. */
async function askWithMarks(path) {
  for (;;) {
    const before = marking;
    await before;
    const answer = await api(path);
    if (marking === before) return answer;
  }
}

function markPresets(key, marks) {
  const marked = (entries) => entries.map((entry) =>
    (markKey(entry) === key ? { ...entry, ...marks } : entry));
  htmail.presets = marked(htmail.presets);
  feedState.available = marked(feedState.available);
}

function showFavorite(key, favorite) {
  markPresets(key, { favorite });
  for (const star of document.querySelectorAll(".star")) {
    if (star.dataset.mark === key) {
      star.setAttribute("aria-pressed", String(favorite));
    }
  }
  settleFavorites();
  // Brings "Favorites only" and its count up to date.
  rail.filter.narrow(htmail.presets);
  if (document.getElementById("feed-dialog").open) {
    feedState.filter.narrow(feedState.available);
  } else {
    renderFeedList();
  }
}

function starButton(entry, id) {
  const key = markKey(entry);
  const star = iconButton("star", "star", `Favorite ${entry.name}`);
  star.dataset.mark = key;
  star.setAttribute("aria-pressed", String(entry.favorite === true));
  star.addEventListener("click", () => {
    const now = star.getAttribute("aria-pressed") === "true";
    if (now) {
      rail.filter.keep(key);
      feedState.filter.keep(key);
    }
    saveInStep(key, {
      now,
      wanted: !now,
      save: async (wanted) => (await markInOrder(
        `/api/presets/${id}/favorite`, { favorite: wanted })).favorite,
      show: (favorite) => showFavorite(key, favorite),
      refused: (err) => {
        const say = document.getElementById("feed-dialog").open
          ? feedSetStatus : setStatus;
        say(err.message, "error");
      },
    });
  });
  return star;
}

/* Brings the Favorites section up to date unless somebody is in the middle
   of the list. True if that changed it. */
function updateFavorites() {
  const inUse = document.querySelector(
    "#preset-list [data-section=favorites] :focus-visible");
  if (rail.pointerInside || inUse) return false;
  const before = rail.favorites.join();
  rail.favorites = htmail.presets.filter((p) => p.favorite).map((p) => p.id);
  return rail.favorites.join() !== before;
}

function settleFavorites() {
  if (!updateFavorites()) return;
  const view = document.getElementById("preset-list").closest(".rail-section");
  const wasScrolled = view.scrollTop > 0;
  const toEnd = view.scrollHeight - view.scrollTop;
  renderPresets();
  // The section is above everything else: what is in view stays in view.
  if (wasScrolled) view.scrollTop = view.scrollHeight - toEnd;
}

/* ---------- rows ---------- */

function presetRow(entry, label, section = "all") {
  const open = plainButton("preset", label);
  open.dataset.id = entry.id;
  open.title = entry.description || entry.name;
  open.addEventListener("click", () => loadPreset(entry.id));

  const tag = iconButton("preset-tags", "tag", `Tags of ${entry.name}`);
  tag.addEventListener("click", () => openTags(entry.id, section));

  const row = document.createElement("div");
  row.className = "preset-row";
  row.dataset.id = entry.id;
  row.dataset.section = section;
  const isOn = htmail.doc?.preset === entry.id;
  row.classList.toggle("is-on", isOn);
  open.classList.toggle("is-on", isOn);
  row.append(starButton(entry, entry.id), open, tag);

  if (entry.source !== "builtin") {
    const del = iconButton("preset-del", "cross", `Delete ${entry.name}`);
    del.addEventListener("click", () => deletePreset(entry));
    row.append(del);
  }
  return row;
}

async function deletePreset(entry) {
  if (!confirm(`Delete the preset "${entry.name}"?`)) return;
  const attempt = async (step) => {
    try {
      await step();
    } catch (err) {
      setStatus(err.message, "error");
    }
  };
  await attempt(() => api(`/api/presets/${entry.id}`, { method: "DELETE" }));
  // After a failure too: another window may have deleted it already.
  await attempt(loadPresetList);
  await attempt(loadFeedStatus);      // Get more offers a download again
}

function downloadedRows(downloaded) {
  const filtering = rail.filter.isOn();
  return byOccasion(downloaded).map(({ occasion, entries }) => {
    if (occasion === null) return presetRow(entries[0], entries[0].name);
    const inUse = entries.some((e) => e.id === htmail.doc?.preset);
    return occasionDetails({
      occasion,
      count: String(entries.length),
      open: rail.groups.isOpen(occasion, filtering, inUse),
      onToggle: (open) => rail.groups.set(occasion, filtering, open),
      rows: entries.map((e) => presetRow(e, splitOccasion(e.name).label)),
    });
  });
}

/* ---------- the list ---------- */

function presetSections(shown) {
  // A filter lists each match once, in its own group.
  const starred = rail.filter.isOn() ? []
    : shown.filter((p) => rail.favorites.includes(p.id));
  const from = (source) => shown.filter((p) => p.source === source);
  const rows = (entries) => entries.map((e) => presetRow(e, e.name));
  return [
    ["Favorites", starred.map((e) => presetRow(e, e.name, "favorites"))],
    ["Built-in", rows(from("builtin"))],
    ["Downloaded", downloadedRows(from("remote"))],
    ["Yours", rows(from("user"))],
  ].filter(([, found]) => found.length);
}

function renderPresets() {
  const list = document.getElementById("preset-list");
  const place = keyboardPlace(list);
  const shown = rail.filter.narrow(htmail.presets);
  list.replaceChildren(...presetSections(shown).flatMap(([title, rows]) => {
    const head = document.createElement("div");
    head.className = "preset-group";
    head.textContent = title;
    return [head, ...rows];
  }));
  if (!shown.length && rail.filter.isOn()) {
    list.append(nothingFound(rail.filter));
  }
  if (place) returnTo(list, place);
}

/* Drawing the list again removes what has the focus. These two note where
   that was and go back to it: the same control of the same preset, or, if
   the preset has gone, the row that took its place. */
function keyboardPlace(list) {
  const focused = document.activeElement;
  if (!list.contains(focused)) return null;
  const row = focused.closest(".preset-row");
  return {
    top: focused.getBoundingClientRect().top,
    occasion: row ? null : focused.textContent,
    id: row?.dataset.id,
    section: row?.dataset.section,
    at: [...list.querySelectorAll(".preset-row")].indexOf(row),
    control: [...(row?.children ?? [])].indexOf(focused),
  };
}

function returnTo(list, place) {
  const rows = [...list.querySelectorAll(".preset-row")];
  // A row in a closed group cannot take the focus.
  const inReach = (row) => !row.closest("details:not([open])");
  const same = rows.filter((row) => row.dataset.id === place.id
                                    && inReach(row));
  const row = same.find((r) => r.dataset.section === place.section)
    ?? same[0];
  const nearest = () => [...rows.slice(place.at),
                         ...rows.slice(0, place.at).reverse()].find(inReach);
  const target = place.occasion !== null
    ? [...list.querySelectorAll("summary")]
        .find((head) => head.textContent === place.occasion)
    : row?.children[place.control] ?? nearest()?.querySelector(".preset");
  if (!target) return;
  target.focus({ preventScroll: true });
  if (!row || row.dataset.section === place.section) {
    list.closest(".rail-section").scrollTop +=
      target.getBoundingClientRect().top - place.top;
  }
}

async function loadPresetList() {
  const { presets, facets, notice } = await askWithMarks("/api/presets");
  htmail.presets = presets;
  htmail.facets = facets ?? htmail.facets;
  const warning = document.getElementById("preset-notice");
  warning.textContent = notice ?? "";
  warning.hidden = !notice;
  updateFavorites();
  renderPresets();
}

async function loadPreset(id) {
  if (htmail.dirty && !confirm("Discard the changes to this email?")) return;
  try {
    const { document: doc } = await api(`/api/presets/${id}`);
    setDocument(doc);
    renderPresets();
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function saveCurrentAsPreset() {
  const name = prompt("Name this preset");
  if (!name) return;
  try {
    await api("/api/presets", {
      method: "POST",
      body: JSON.stringify({ name, document: htmail.doc }),
    });
    await loadPresetList();
    setStatus(`Saved "${name}"`, "good");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function wirePresets() {
  const list = document.getElementById("preset-list");
  rail.filter = createFilterBar({
    host: document.getElementById("preset-filter"),
    floating: true,
    onChange: () => {
      rail.groups.filterChanged();
      renderPresets();
      list.closest(".rail-section").scrollTop = 0;
    },
  });

  list.addEventListener("pointerenter", () => { rail.pointerInside = true; });
  list.addEventListener("pointerleave", () => {
    rail.pointerInside = false;
    settleFavorites();
  });
  // Once the focus has landed: drawing the list now would remove the very
  // row it is on its way to.
  list.addEventListener("focusout", () => setTimeout(settleFavorites));

  document.getElementById("save-preset")
    .addEventListener("click", saveCurrentAsPreset);
}
