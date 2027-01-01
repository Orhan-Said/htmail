/* The search box, the Filter button and its panel. One of these stands over
   the preset list in the rail and another over the list in Get more. */

function textSpan(className, text = "") {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

function plainButton(className, text) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = text;
  return button;
}

/* Puts a filter in `host` and its panel in `panelHost`. onChange is called
   after each change; the list then asks narrow(entries) what to show.
   A floating panel closes when the person clicks anywhere else. */
function createFilterBar({ host, panelHost = host, floating = false,
                           onChange }) {
  let filter = NO_FILTER;
  let last = { entries: [], facets: [] };
  let drawnFor = null;

  const query = document.createElement("input");
  query.type = "search";
  query.className = "filter-query";
  query.placeholder = "Search";
  query.autocomplete = "off";
  query.spellcheck = false;
  query.setAttribute("aria-label", "Search presets");

  const toggle = plainButton("ghost-btn filter-toggle", "");
  const number = textSpan("filter-number");
  toggle.append(icon("filter"), textSpan("", "Filter"), " ", number);

  const line = document.createElement("div");
  line.className = "filter-line";
  line.setAttribute("role", "search");
  line.append(query, toggle);

  const found = textSpan("filter-found");
  found.setAttribute("role", "status");
  const chips = textSpan("filter-chips");
  const clearAll = plainButton("text-btn filter-clear", "Clear all");
  const active = document.createElement("div");
  active.className = "filter-active";
  active.append(found, chips, clearAll);

  const panel = document.createElement("div");
  panel.className = floating ? "filter-panel is-floating" : "filter-panel";
  panel.id = `${host.id}-panel`;
  panel.hidden = true;
  panel.setAttribute("role", "group");
  panel.setAttribute("aria-label", "Filters");
  toggle.setAttribute("aria-controls", panel.id);
  toggle.setAttribute("aria-expanded", "false");

  host.classList.add("filter");
  host.append(line, active);
  panelHost.prepend(panel);
  if (panelHost === host) line.after(panel);

  function change(next) {
    filter = { ...next, kept: new Set() };
    onChange();
  }

  function clear() {
    query.value = "";
    change(NO_FILTER);
    query.focus();
  }

  function showPanel(open) {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    panelHost.classList.toggle("has-panel", open);
    if (open) drawPanel();
  }

  function choice({ key, value, label, onPick }) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.addEventListener("change", onPick);
    const row = document.createElement("label");
    row.className = "choice";
    row.dataset.choice = JSON.stringify([key, value]);
    row.append(box, textSpan("choice-name", label), " ",
               textSpan("choice-count"));
    return row;
  }

  function drawPanel() {
    const { facets, favorites } = last;
    // The choices only change with the list, so most of the time the panel
    // is kept as it is, focus and scroll position included.
    const layout = JSON.stringify(facets.map(({ key, choices }) =>
      [key, choices.map(({ value, label }) => [value, label])]));
    if (layout !== drawnFor) {
      drawnFor = layout;
      const starred = choice({
        key: "favorites", value: "", label: "Favorites only",
        onPick: () => change({ ...filter, favorites: !filter.favorites }),
      });
      panel.replaceChildren(starred, ...facets.map((facet) => {
        const legend = document.createElement("legend");
        legend.textContent = facet.label;
        const set = document.createElement("fieldset");
        set.className = "facet";
        set.append(legend, ...facet.choices.map(({ value, label }) => choice({
          key: facet.key, value, label,
          onPick: () => change(withChoice(filter, facet.key, value, label)),
        })));
        return set;
      }));
    }

    const state = new Map(facets.flatMap(({ key, choices }) =>
      choices.map(({ value, count }) => [JSON.stringify([key, value]),
        { count, on: filter.chosen.get(key)?.has(value) ?? false }])));
    state.set(JSON.stringify(["favorites", ""]),
              { count: favorites, on: filter.favorites });
    for (const row of panel.querySelectorAll(".choice")) {
      const { count, on } = state.get(row.dataset.choice);
      const box = row.querySelector("input");
      box.checked = on;
      // Never the one in use: a disabled box cannot keep the focus.
      box.disabled = !on && count === 0 && box !== document.activeElement;
      row.querySelector(".choice-count").textContent = count;
    }
  }

  function chip(label, onRemove) {
    const button = plainButton("filter-chip", label);
    button.setAttribute("aria-label", `Remove the filter ${label}`);
    button.append(icon("cross"));
    button.addEventListener("click", () => {
      const at = [...chips.children].indexOf(button);
      onRemove();
      (chips.children[Math.min(at, chips.children.length - 1)] ?? query)
        .focus();
    });
    return button;
  }

  function drawActive() {
    const picked = last.facets.flatMap(({ key, choices }) =>
      choices.filter(({ value }) => filter.chosen.get(key)?.has(value))
        .map(({ value, label }) => chip(label, () =>
          change(withChoice(filter, key, value, label)))));
    const starred = filter.favorites
      ? [chip("Favorites only", () =>
          change({ ...filter, favorites: false }))] : [];
    chips.replaceChildren(...starred, ...picked);
    const on = isFiltering(filter);
    active.classList.toggle("is-on", on);
    clearAll.hidden = !on;
    found.textContent = on
      ? `${last.shown.length} of ${last.entries.length}` : "";
    number.textContent = chips.children.length || "";
  }

  query.addEventListener("input", () =>
    change({ ...filter, query: query.value }));
  toggle.addEventListener("click", () => showPanel(panel.hidden));
  clearAll.addEventListener("click", clear);

  // Escape undoes one thing at a time. Left alone it would close the whole
  // of Get more while somebody only wanted the panel gone.
  const onEscape = (event) => {
    if (event.key !== "Escape") return;
    if (!panel.hidden) {
      if (panel.contains(document.activeElement)) toggle.focus();
      showPanel(false);
    } else if (event.target === query && query.value) {
      query.value = "";
      change({ ...filter, query: "" });
    } else {
      return;
    }
    event.preventDefault();
  };
  line.addEventListener("keydown", onEscape);
  active.addEventListener("keydown", onEscape);
  panel.addEventListener("keydown", onEscape);

  if (floating) {
    document.addEventListener("pointerdown", ({ target }) => {
      if (!panel.hidden && !panelHost.closest(".rail").contains(target)) {
        showPanel(false);
      }
    });
    // A click in the preview stays in its frame. All this page hears of it
    // is that the frame has the focus now.
    window.addEventListener("blur", () => {
      if (document.activeElement.tagName === "IFRAME") showPanel(false);
    });
  }

  return {
    clear,
    focus: () => query.focus(),
    isOn: () => isFiltering(filter),
    /* The entries to show. Also brings the counts and chips up to date. */
    narrow(entries) {
      const result = filterEntries(entries, filter, htmail.facets);
      last = { ...result, entries };
      if (!panel.hidden) drawPanel();
      drawActive();
      return result.shown;
    },
    /* A preset unstarred while only favorites show keeps its row, so the
       next one does not slide under the pointer. */
    keep(key) {
      if (filter.favorites) {
        filter = { ...filter, kept: new Set([...filter.kept, key]) };
      }
    },
    show(visible) {
      line.hidden = !visible;
      active.hidden = !visible;
      if (!visible) showPanel(false);
    },
  };
}

/* What stands in for a list when nothing matches. */
function nothingFound(bar) {
  const button = plainButton("text-btn", "Clear search and filters");
  button.addEventListener("click", bar.clear);
  const box = document.createElement("div");
  box.className = "empty";
  box.append(textSpan("empty-text", "No presets match."), button);
  return box;
}
