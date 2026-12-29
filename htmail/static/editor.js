/* The block editor: palette, zones, per-type field widgets.
   FIELDS mirrors the server's SPECS table; the server remains the authority
   and rejects anything this misses. */

const NEW_BLOCK = {
  heading: () => ({ type: "heading", text: "Heading", level: 1 }),
  paragraph: () => ({ type: "paragraph", text: "Write something here." }),
  button: () => ({ type: "button", label: "Read more",
                   href: "https://example.com" }),
  image: () => ({ type: "image", src: "https://placehold.co/1200x600/png",
                  alt: "Describe the image" }),
  divider: () => ({ type: "divider" }),
  list: () => ({ type: "list", items: ["First item", "Second item"] }),
  quote: () => ({ type: "quote", text: "A quoted line.", cite: "" }),
  signature: () => ({ type: "signature", name: "Your Name" }),
  social: () => ({ type: "social",
                   links: [{ network: "github", href: "https://github.com/" }] }),
  spacer: () => ({ type: "spacer", height: 24 }),
  linkrow: () => ({ type: "linkrow",
                    links: [{ label: "Docs", href: "https://example.com" }] }),
  smallprint: () => ({ type: "smallprint", text: "Small print goes here." }),
};

const ALIGN = ["left", "center"];
const NETWORKS = ["github", "linkedin", "x", "mastodon", "instagram",
                  "youtube", "bluesky", "website"];

// field name -> [widget, label, options]
const FIELDS = {
  heading: [["text", "text", "Text"], ["level", "select", "Size", [1, 2]],
            ["align", "select", "Align", ALIGN]],
  paragraph: [["text", "textarea", "Text"], ["align", "select", "Align", ALIGN]],
  button: [["label", "text", "Label"], ["href", "text", "Link"],
           ["align", "select", "Align", ALIGN]],
  image: [["src", "text", "Image URL"], ["alt", "text", "Alt text"],
          ["width", "number", "Width"], ["href", "text", "Links to"]],
  divider: [["style", "select", "Style", ["solid", "dashed"]],
            ["spacing", "select", "Spacing", ["sm", "md", "lg"]]],
  list: [["items", "strings", "Items"], ["ordered", "check", "Numbered"]],
  quote: [["text", "textarea", "Quote"], ["cite", "text", "Attribution"]],
  signature: [["name", "text", "Name"], ["title", "text", "Role"],
              ["company", "text", "Company"], ["email", "text", "Email"],
              ["phone", "text", "Phone"], ["url", "text", "Website"]],
  social: [["links", "links", "Links", "network", NETWORKS]],
  spacer: [["height", "number", "Height"]],
  linkrow: [["links", "links", "Links", "label", null]],
  smallprint: [["text", "textarea", "Text"]],
};

function newId() {
  return (crypto.randomUUID?.() || String(Math.random())).slice(0, 8);
}

function buildPalette() {
  const palette = document.getElementById("palette");
  palette.textContent = "";
  for (const type of Object.keys(NEW_BLOCK)) {
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "tile";
    tile.textContent = type;
    tile.addEventListener("click", () => addBlock(htmail.activeZone, type));
    palette.append(tile);
  }
}

function setActiveZone(zone) {
  htmail.activeZone = zone;
  document.getElementById("active-zone-name").textContent = zone;
  document.querySelectorAll(".zone").forEach((el) => {
    el.classList.toggle("is-active", el.dataset.zone === zone);
  });
}

function addBlock(zone, type) {
  const block = { id: newId(), ...NEW_BLOCK[type]() };
  htmail.doc[zone].blocks.push(block);
  renderEditor();
  touch();
}

function removeBlock(zone, id) {
  const zoneObj = htmail.doc[zone];
  zoneObj.blocks = zoneObj.blocks.filter((b) => b.id !== id);
  renderEditor();
  touch();
}

function moveBlock(zone, id, delta) {
  const blocks = htmail.doc[zone].blocks;
  const i = blocks.findIndex((b) => b.id === id);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= blocks.length) return;
  [blocks[i], blocks[j]] = [blocks[j], blocks[i]];
  renderEditor();
  touch();
}

/* ---------- widgets ---------- */

function labelled(text, control) {
  const wrap = document.createElement("label");
  wrap.className = "field";
  const span = document.createElement("span");
  span.className = "label";
  span.textContent = text;
  wrap.append(span, control);
  return wrap;
}

function widgetFor(block, spec, onChange) {
  const [name, kind, labelText, options, choices] = spec;

  if (kind === "textarea" || kind === "text" || kind === "number") {
    const input = document.createElement(
      kind === "textarea" ? "textarea" : "input");
    if (kind === "number") input.type = "number";
    input.value = block[name] ?? "";
    input.addEventListener("input", () => {
      block[name] = kind === "number" ? Number(input.value) : input.value;
      onChange();
    });
    return labelled(labelText, input);
  }

  if (kind === "select") {
    const select = document.createElement("select");
    for (const option of options) {
      const el = document.createElement("option");
      el.value = String(option);
      el.textContent = String(option);
      el.selected = String(block[name]) === String(option);
      select.append(el);
    }
    select.addEventListener("change", () => {
      const raw = select.value;
      block[name] = /^\d+$/.test(raw) ? Number(raw) : raw;
      onChange();
    });
    return labelled(labelText, select);
  }

  if (kind === "check") {
    const wrap = document.createElement("label");
    wrap.className = "field checkline";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = Boolean(block[name]);
    input.addEventListener("change", () => {
      block[name] = input.checked;
      onChange();
    });
    const span = document.createElement("span");
    span.className = "label";
    span.textContent = labelText;
    wrap.append(input, span);
    return wrap;
  }

  if (kind === "strings") return stringListWidget(block, name, labelText, onChange);
  if (kind === "links") {
    return linkListWidget(block, name, labelText, options, choices, onChange);
  }
  return document.createTextNode("");
}

function rowRemoveButton(title, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "icon-btn danger";
  btn.textContent = "×";
  btn.title = title;
  btn.addEventListener("click", onClick);
  return btn;
}

function addRowButton(text, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost-btn";
  btn.textContent = text;
  btn.addEventListener("click", onClick);
  return btn;
}

function stringListWidget(block, name, labelText, onChange) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const head = document.createElement("span");
  head.className = "label";
  head.textContent = labelText;
  wrap.append(head);

  block[name].forEach((value, index) => {
    const row = document.createElement("div");
    row.className = "repeat-row";
    const input = document.createElement("input");
    input.value = value;
    input.addEventListener("input", () => {
      block[name][index] = input.value;
      onChange();
    });
    row.append(input, rowRemoveButton("Remove item", () => {
      block[name].splice(index, 1);
      renderEditor();
      onChange();
    }));
    wrap.append(row);
  });

  wrap.append(addRowButton("Add item", () => {
    block[name].push("New item");
    renderEditor();
    onChange();
  }));
  return wrap;
}

function linkListWidget(block, name, labelText, keyName, choices, onChange) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const head = document.createElement("span");
  head.className = "label";
  head.textContent = labelText;
  wrap.append(head);

  block[name].forEach((link, index) => {
    const row = document.createElement("div");
    row.className = "repeat-row";

    let keyInput;
    if (choices) {
      keyInput = document.createElement("select");
      for (const choice of choices) {
        const option = document.createElement("option");
        option.value = choice;
        option.textContent = choice;
        option.selected = link[keyName] === choice;
        keyInput.append(option);
      }
      keyInput.addEventListener("change", () => {
        link[keyName] = keyInput.value;
        onChange();
      });
    } else {
      keyInput = document.createElement("input");
      keyInput.value = link[keyName] ?? "";
      keyInput.placeholder = "Label";
      keyInput.addEventListener("input", () => {
        link[keyName] = keyInput.value;
        onChange();
      });
    }

    const href = document.createElement("input");
    href.value = link.href ?? "";
    href.placeholder = "https://";
    href.addEventListener("input", () => {
      link.href = href.value;
      onChange();
    });

    row.append(keyInput, href, rowRemoveButton("Remove link", () => {
      block[name].splice(index, 1);
      renderEditor();
      onChange();
    }));
    wrap.append(row);
  });

  wrap.append(addRowButton("Add link", () => {
    block[name].push(choices
      ? { [keyName]: choices[0], href: "https://example.com" }
      : { [keyName]: "Label", href: "https://example.com" });
    renderEditor();
    onChange();
  }));
  return wrap;
}

/* ---------- rendering ---------- */

function blockError(zone, index) {
  // Server errors arrive as "body.blocks[2].href"; show them on the block.
  if (!htmail.errorPath) return null;
  const prefix = `${zone}.blocks[${index}]`;
  return htmail.errorPath.startsWith(prefix) ? htmail.errorPath : null;
}

function renderBlock(zone, block, index, total) {
  const el = document.createElement("article");
  el.className = "block";

  const head = document.createElement("div");
  head.className = "block-head";
  const type = document.createElement("span");
  type.className = "block-type";
  type.textContent = block.type;
  head.append(type);

  const tools = document.createElement("div");
  tools.className = "block-tools";
  const up = document.createElement("button");
  up.type = "button";
  up.className = "icon-btn";
  up.textContent = "↑";
  up.title = "Move up";
  up.disabled = index === 0;
  up.addEventListener("click", () => moveBlock(zone, block.id, -1));

  const down = document.createElement("button");
  down.type = "button";
  down.className = "icon-btn";
  down.textContent = "↓";
  down.title = "Move down";
  down.disabled = index === total - 1;
  down.addEventListener("click", () => moveBlock(zone, block.id, 1));

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "icon-btn danger";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => removeBlock(zone, block.id));

  tools.append(up, down, remove);
  head.append(tools);

  const body = document.createElement("div");
  body.className = "block-body";
  for (const spec of FIELDS[block.type] || []) {
    body.append(widgetFor(block, spec, touch));
  }

  el.append(head, body);

  const path = blockError(zone, index);
  if (path) {
    el.classList.add("has-error");
    const message = document.createElement("p");
    message.className = "block-error";
    message.textContent = document.getElementById("status").textContent;
    el.append(message);
  }
  return el;
}

function renderEditor() {
  const root = document.getElementById("zones");
  if (!htmail.doc) return;
  root.textContent = "";

  for (const zone of ZONES) {
    const section = document.createElement("section");
    section.className = "zone";
    section.dataset.zone = zone;
    section.classList.toggle("is-active", htmail.activeZone === zone);
    section.addEventListener("click", () => setActiveZone(zone));

    const head = document.createElement("div");
    head.className = "zone-head";
    const title = document.createElement("h2");
    title.className = "label";
    title.textContent = zone;
    const count = document.createElement("span");
    count.className = "zone-count";
    const n = htmail.doc[zone].blocks.length;
    count.textContent = n === 1 ? "1 element" : `${n} elements`;
    head.append(title, count);
    section.append(head);

    if (!n) {
      const empty = document.createElement("p");
      empty.className = "empty";
      // Not "on the left": the palette sits above the editor on narrow screens.
      empty.textContent = `Nothing in the ${zone} yet. Add an element from the palette.`;
      section.append(empty);
    }

    htmail.doc[zone].blocks.forEach((block, i) => {
      section.append(renderBlock(zone, block, i, n));
    });

    root.append(section);
  }
}
