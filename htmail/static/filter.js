/* Which presets match a search and a set of filters. No page here: the
   filter bar draws what this works out, for the rail and for Get more.

   Choices inside one facet widen the result and facets narrow it.
   htmail/search.py has the same rules for the MCP server, except that it
   does not tell a tag of the person's own from one a preset comes with. */

const PLAIN_LETTERS = { "ı": "i", "ə": "e", "ß": "ss", "ł": "l", "ø": "o",
                        "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe",
                        "ς": "σ" };
const SPECIAL_LETTER = new RegExp(
  `[${Object.keys(PLAIN_LETTERS).join("")}]`, "g");

/* Text as it is compared: "Şəkərbura" becomes "sekerbura". The marks go
   first as well as last: putting a long run of them in order, which a feed
   can send, takes time that grows with its square. */
function foldText(text) {
  return text.replace(/\p{M}/gu, "").normalize("NFKD")
    .replace(/\p{M}/gu, "").toLowerCase()
    .replace(SPECIAL_LETTER, (letter) => PLAIN_LETTERS[letter]);
}

/* Two spellings of one of the person's own tags, as tags.own_key does it. */
function ownTagKey(tag) {
  return tag.normalize("NFC").replace(/[İIı]/g, "i").toLowerCase();
}

/* A tag this version has no words for: "easter-egg" is "Easter egg". */
function unknownTagLabel(tag) {
  const words = tag.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/* {tag: {facet, label}} for every tag the server named. */
function tagIndex(vocabulary) {
  return new Map(vocabulary.flatMap(({ key, tags }) =>
    tags.map(({ tag, label }) => [tag, { facet: key, label }])));
}

/* A built-in preset, its download and its offer in Get more are one preset
   to a favorite. One of the person's own is another. */
function markKey(entry) {
  return entry.source === "user" ? entry.id
    : `catalogue:${entry.id.split(":").pop()}`;
}

const NO_FILTER = Object.freeze({
  query: "",
  favorites: false,
  chosen: new Map(),   // facet -> Map of value -> label
  kept: new Set(),     // unstarred while only favorites show: still shown
});

function isFiltering(filter) {
  return filter.query.trim() !== "" || filter.favorites
    || filter.chosen.size > 0;
}

/* The filter with one choice turned on, or off if it was on. */
function withChoice(filter, facet, value, label) {
  const values = new Map(filter.chosen.get(facet));
  if (!values.delete(value)) values.set(value, label);
  const others = [...filter.chosen].filter(([key]) => key !== facet);
  return { ...filter, kept: new Set(), chosen: new Map(
    values.size ? [...others, [facet, values]] : others) };
}

/* What one preset can be found by. Worked out once for each entry: they are
   replaced, never changed. */
const traitsSeen = new WeakMap();

function traitsOf(entry, tagInfo) {
  if (traitsSeen.has(entry)) return traitsSeen.get(entry);
  const facets = new Map();
  const add = (facet, value, label) => {
    facets.set(facet, new Map([...(facets.get(facet) ?? []), [value, label]]));
  };
  const name = String(entry.name);
  // A colon in a name of the person's own is only a colon.
  const { occasion } = entry.source === "user" ? {} : splitOccasion(name);
  if (occasion) add("occasion", occasion, occasion);
  const words = [name, String(entry.description ?? "")];
  for (const tag of entry.tags ?? []) {
    const { facet, label } = tagInfo.get(tag)
      ?? { facet: "more", label: unknownTagLabel(tag) };
    add(facet, tag, label);
    words.push(tag, label);
  }
  for (const tag of entry.own_tags ?? []) {
    add("own", ownTagKey(tag), tag);
    words.push(tag);
  }
  const traits = { text: foldText(words.join("\n")), facets };
  traitsSeen.set(entry, traits);
  return traits;
}

/* { shown, favorites, facets }: the entries that match; how many favorites
   the rest of the filter leaves; and for each facet its choices in order,
   { value, label, count }, where count is what the choice would give with
   the other facets as they are. */
function filterEntries(entries, filter, vocabulary) {
  const tagInfo = tagIndex(vocabulary);
  const words = foldText(filter.query).split(/\s+/).filter(Boolean);
  const wanted = [...filter.chosen];
  const found = new Map();
  const shown = [];
  let favorites = 0;

  for (const entry of entries) {
    const { text, facets } = traitsOf(entry, tagInfo);
    const starred = entry.favorite || filter.kept.has(markKey(entry));
    const hasWords = words.every((word) => text.includes(word));
    const missed = wanted.filter(([facet, values]) =>
      ![...values.keys()].some((value) => facets.get(facet)?.has(value)));
    if (hasWords && !missed.length && starred) favorites += 1;
    const allowed = hasWords && (starred || !filter.favorites);
    if (allowed && !missed.length) shown.push(entry);

    for (const [facet, values] of facets) {
      const counts = allowed && missed.every(([key]) => key === facet);
      if (!found.has(facet)) found.set(facet, new Map());
      for (const [value, label] of values) {
        const was = found.get(facet).get(value) ?? { value, label, count: 0 };
        found.get(facet).set(value,
          { ...was, count: was.count + (counts ? 1 : 0) });
      }
    }
  }
  return { shown, favorites, facets: orderedFacets(found, wanted, vocabulary) };
}

function orderedFacets(found, wanted, vocabulary) {
  const byLabel = (a, b) => a.label.localeCompare(b.label);
  const known = vocabulary.map(({ key, label, tags }) => {
    const order = new Map(tags.map(({ tag }, at) => [tag, at]));
    return { key, label,
             sort: (a, b) => order.get(a.value) - order.get(b.value) };
  });
  return [
    { key: "own", label: "My tags", sort: byLabel },
    { key: "occasion", label: "Occasion", sort: byLabel },
    ...known,
    { key: "more", label: "More", sort: byLabel },
  ].map(({ key, label, sort }) => {
    const choices = new Map(found.get(key));
    // Chosen, and since gone from the list: it still has to be undone.
    for (const [value, name] of new Map(wanted).get(key) ?? []) {
      if (!choices.has(value)) {
        choices.set(value, { value, label: name, count: 0 });
      }
    }
    return { key, label, choices: [...choices.values()].sort(sort) };
  }).filter(({ choices }) => choices.length);
}
