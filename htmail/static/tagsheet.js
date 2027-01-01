/* The dialog for the tags of one preset: the ones it comes with, which are
   fixed, and the person's own. Each addition and removal is saved at once. */

let taggedId = null;
let taggedFrom = "all";         // the section of the row it was opened from

function taggedPreset() {
  return htmail.presets.find((p) => p.id === taggedId);
}

/* Whether the dialog is open on this preset. Saving can take a while, and by
   then it may be closed, or open on another. */
function isTagging(id) {
  return taggedId === id && document.getElementById("tags-dialog").open;
}

function tagsSetStatus(message) {
  const el = document.getElementById("tags-status");
  el.textContent = message;
  el.className = message ? "status is-error" : "status";
}

function tagItem(text, onRemove) {
  const item = document.createElement("li");
  item.className = "tag";
  item.append(textSpan("tag-name", text));
  if (onRemove) {
    const remove = iconButton("tag-remove", "cross", `Remove the tag ${text}`);
    remove.addEventListener("click", onRemove);
    item.append(remove);
  }
  return item;
}

function drawTags() {
  const entry = taggedPreset();
  const known = tagIndex(htmail.facets);
  const fixed = (entry.tags ?? []).map((tag) =>
    tagItem(known.get(tag)?.label ?? unknownTagLabel(tag)));
  document.getElementById("tags-preset").textContent = entry.name;
  document.getElementById("tags-fixed").replaceChildren(...fixed);
  document.getElementById("tags-fixed-part").hidden = !fixed.length;
  document.getElementById("tags-own").replaceChildren(
    ...(entry.own_tags ?? []).map((tag) =>
      tagItem(tag, async () => {
        await changeTags({ remove: [tag] });
        document.getElementById("tags-input").focus();
      })));

  // The tags used on other presets, to pick rather than type again.
  const used = new Map(htmail.presets.flatMap((p) => p.own_tags ?? [])
    .map((tag) => [ownTagKey(tag), tag]));
  for (const tag of entry.own_tags ?? []) used.delete(ownTagKey(tag));
  document.getElementById("tags-used").replaceChildren(
    ...[...used.values()].sort((a, b) => a.localeCompare(b)).map((tag) => {
      const option = document.createElement("option");
      option.value = tag;
      return option;
    }));
}

/* True once saved. What the server refuses is said in the dialog. */
async function changeTags(change) {
  const id = taggedId;
  const key = markKey(taggedPreset());
  try {
    const { own_tags: own } = await markInOrder(
      `/api/presets/${id}/tags`, change);
    markPresets(key, { own_tags: own });
    renderPresets();
    renderFeedList();     // an update offered there has them too
    if (isTagging(id)) {
      drawTags();
      tagsSetStatus("");
    }
    return true;
  } catch (err) {
    if (isTagging(id)) tagsSetStatus(err.message);
    else setStatus(err.message, "error");
    return false;
  }
}

async function addTypedTags() {
  const id = taggedId;
  const input = document.getElementById("tags-input");
  const typed = input.value;
  const tags = typed.split(/[,،、，]/).filter((tag) => tag.trim());
  if (!tags.length) return true;
  input.value = "";
  const added = await changeTags({ add: tags });
  // Back to be corrected, unless another is being typed by now.
  if (!added && isTagging(id) && !input.value) input.value = typed;
  return added;
}

function openTags(id, section) {
  taggedId = id;
  taggedFrom = section;
  drawTags();
  tagsSetStatus("");
  const input = document.getElementById("tags-input");
  input.value = "";
  const dialog = document.getElementById("tags-dialog");
  dialog.showModal();
  input.focus();
}

function wireTags() {
  const dialog = document.getElementById("tags-dialog");
  document.getElementById("tags-form").addEventListener("submit", (event) => {
    event.preventDefault();
    addTypedTags();
  });
  document.getElementById("tags-done").addEventListener("click", async () => {
    const id = taggedId;
    if (await addTypedTags() && isTagging(id)) dialog.close();
  });
  // A dialog gives the focus back to the button that opened it, but the
  // list has been drawn again since if a tag was changed. A favorite has a
  // second row, and a filter by the tag just removed leaves none.
  dialog.addEventListener("close", () => {
    const rows = [...document.querySelectorAll("#preset-list .preset-row")]
      .filter((row) => row.dataset.id === taggedId);
    const row = rows.find((r) => r.dataset.section === taggedFrom) ?? rows[0];
    if (row) row.querySelector(".preset-tags").focus({ preventScroll: true });
    else rail.filter.focus();
  });
}
