/* Presets grouped by occasion, for the rail and the Get more dialog.

   A feed preset called "Christmas: Garland" is listed as Garland under
   Christmas. The feed is untrusted, so a name is only ever compared or set
   as textContent. */

function splitOccasion(name) {
  const at = name.indexOf(": ");
  const occasion = at < 0 ? "" : name.slice(0, at).trim();
  const label = name.slice(at + 2).trim();
  return occasion && label ? { occasion, label }
                           : { occasion: null, label: name };
}

const byName = new Intl.Collator();

/* [{ occasion, entries }], both by name. The entries come in the order of
   their ids, which nobody sees. A preset with no occasion is an item of its
   own among the groups. */
function byOccasion(entries) {
  const groups = new Map();
  const ordered = [...entries].sort((a, b) => byName.compare(a.name, b.name));
  for (const entry of ordered) {
    const { occasion } = splitOccasion(entry.name);
    const key = occasion ?? entry;
    groups.set(key, {
      occasion, entries: [...(groups.get(key)?.entries ?? []), entry],
    });
  }
  return [...groups.values()];
}

/* Which groups of one list are open. While a filter is on they all are, and
   closing one lasts until the filter changes. What the person opened and
   closed before comes back when the filter goes. */
function openGroups() {
  let chosen = new Map();
  let whileFiltering = new Map();
  return {
    isOpen: (occasion, filtering, otherwise) => (filtering
      ? whileFiltering.get(occasion) ?? true
      : chosen.get(occasion) ?? otherwise),
    set(occasion, filtering, open) {
      if (filtering) {
        whileFiltering = new Map([...whileFiltering, [occasion, open]]);
      } else {
        chosen = new Map([...chosen, [occasion, open]]);
      }
    },
    filterChanged() { whileFiltering = new Map(); },
  };
}

/* A closed or open <details> for one occasion. onToggle hears only what the
   person does: the toggle event also fires for groups drawn open. */
function occasionDetails({ occasion, count, open, onToggle, rows }) {
  const summary = document.createElement("summary");
  summary.className = "occasion-head";
  summary.append(textSpan("occasion-name", occasion),
                 textSpan("occasion-count", count));

  const details = document.createElement("details");
  details.className = "occasion";
  details.open = open;
  details.append(summary, ...rows);
  summary.addEventListener("click", () => onToggle(!details.open));
  return details;
}
