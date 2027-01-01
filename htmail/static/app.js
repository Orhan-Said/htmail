/* State, transport and the live preview.
   One state object; every mutation calls refreshPreview(). */

const htmail = {
  doc: null,
  presets: [],
  facets: [],            // the tags there are, as the server lists them
  activeZone: "body",
  previewWidth: 640,
  theme: "system",
  dirty: false,
  errorPath: null,
  previewPatienceMs: 15000,
};

const TOKEN = window.HTMAIL_TOKEN;
const ZONES = ["header", "body", "footer"];

async function api(path, options = {}) {
  // The token goes on every API call, reads included: without it any local
  // process could list accounts and read drafts.
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-HTMail-Token": TOKEN,
      ...(options.headers || {}),
    },
  });
  const body = await response.json().catch(() => ({
    error: `${response.status} ${response.statusText}`,
  }));
  if (!response.ok) {
    const err = new Error(body.error || "Request failed");
    err.path = body.path || null;
    err.body = body;
    throw err;
  }
  return body;
}

function setStatus(message, kind = "") {
  const el = document.getElementById("status");
  el.textContent = message;
  el.className = kind ? `status is-${kind}` : "status";
}

/* ---------- preview ---------- */

/* ---------- appearance ---------- */

// Three states, not two. Two would mean picking "light" on a dark-mode
// machine is indistinguishable from "follow the system", so the choice
// silently stops applying the moment the system flips.
const THEMES = ["system", "light", "dark"];
const THEME_KEY = "htmail-theme";
// Words, not a cryptic single letter: every other label in this interface
// says what it is, and "A" for "auto" explains nothing.
const THEME_GLYPH = { system: "auto", light: "light", dark: "dark" };
const THEME_LABEL = {
  system: "Appearance: follow system setting",
  light: "Appearance: light",
  dark: "Appearance: dark",
};

function readTheme() {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    return THEMES.includes(saved) ? saved : "system";
  } catch (err) {
    return "system";
  }
}

function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", theme);
  }
  try {
    if (theme === "system") {
      localStorage.removeItem(THEME_KEY);
    } else {
      localStorage.setItem(THEME_KEY, theme);
    }
  } catch (err) {
    // Private browsing. The theme still applies for this session.
  }
  const button = document.getElementById("theme-toggle");
  document.getElementById("theme-glyph").textContent = THEME_GLYPH[theme];
  button.setAttribute("aria-label", THEME_LABEL[theme]);
  button.setAttribute("title", THEME_LABEL[theme]);
  htmail.theme = theme;
}

function cycleTheme() {
  const next = THEMES[(THEMES.indexOf(readTheme()) + 1) % THEMES.length];
  applyTheme(next);
}

/* ---------- preview ---------- */

// Renders are debounced and asynchronous, so two can be in flight and the
// older can answer last. Each carries a generation; only the newest may
// touch the preview. previewSettled resolves once the newest has finished
// loading in the frame, or has failed, which is what Send waits on: nothing
// goes out that was not on screen. previewFailure says which it was.
let previewTimer = null;
let renderGeneration = 0;
let previewSettled = Promise.resolve();
let settlePreview = null;
let previewFailure = null;

function refreshPreview() {
  const frame = document.getElementById("preview");
  frame.classList.add("is-loading");
  clearTimeout(previewTimer);
  const generation = ++renderGeneration;
  if (!settlePreview) {
    previewSettled = new Promise((resolve) => { settlePreview = resolve; });
  }
  previewTimer = setTimeout(async () => {
    let html = null;
    let failure = null;
    try {
      ({ html } = await api("/api/render", {
        method: "POST",
        body: JSON.stringify({ document: htmail.doc }),
      }));
    } catch (err) {
      failure = err;
    }
    if (generation !== renderGeneration) return;  // a newer edit superseded it
    if (failure) {
      // A rejected URL or bad field should point at the field, not just
      // shout in the corner.
      htmail.errorPath = failure.path;
      setStatus(failure.path ? `${failure.path}: ${failure.message}`
                             : failure.message, "error");
    } else {
      await showInFrame(frame, html);
      if (generation !== renderGeneration) return;
      htmail.errorPath = null;
      setStatus("");
    }
    previewFailure = failure;
    frame.classList.remove("is-loading");
    renderEditor();
    settlePreview();
    settlePreview = null;
  }, 250);
}

function showInFrame(frame, html) {
  // Until the frame's load event the previous preview is still on screen.
  return new Promise((resolve) => {
    frame.addEventListener("load", resolve, { once: true });
    frame.srcdoc = html;
  });
}

async function previewCaughtUp() {
  // A failed render is tried once more first: a dropped connection should
  // not need an edit to clear it.
  if (previewFailure && !settlePreview) refreshPreview();
  await previewSettledWithin(htmail.previewPatienceMs);
  if (previewFailure) {
    // The frame still shows an earlier edit than the one that would go out.
    throw new Error("The preview could not show your latest edit "
                    + `(${previewFailure.message}). Fix that, then try again.`);
  }
}

async function previewSettledWithin(patience) {
  // A loop, not one await: an edit made while waiting starts a new render.
  // Bounded, because a render that never answers would otherwise hold Send
  // disabled for good.
  const deadline = Date.now() + patience;
  while (settlePreview) {
    let timer = null;
    const late = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(
        "The preview did not finish updating. Check that htmail is still "
        + "running, then try again.")), Math.max(0, deadline - Date.now()));
    });
    try {
      await Promise.race([previewSettled, late]);
    } finally {
      clearTimeout(timer);
    }
  }
}

function setPreviewWidth(width) {
  htmail.previewWidth = width;
  document.getElementById("preview").style.width = `${width}px`;
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("is-on", Number(btn.dataset.width) === width);
  });
}

/* ---------- document ---------- */

function setDocument(doc) {
  htmail.doc = doc;
  htmail.dirty = false;
  htmail.activeZone = "body";
  if (typeof state !== "undefined") state.messageId = null;  // a new draft
  document.getElementById("subject").value = doc.subject || "";
  renderEditor();
  refreshPreview();
}

function touch() {
  htmail.dirty = true;
  refreshPreview();
}

/* ---------- boot ---------- */

async function htmailBoot() {
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () =>
      setPreviewWidth(Number(btn.dataset.width)));
  });

  document.getElementById("subject").addEventListener("input", (e) => {
    htmail.doc.subject = e.target.value;
    touch();
  });

  applyTheme(readTheme());
  document.getElementById("theme-toggle")
    .addEventListener("click", cycleTheme);

  buildPalette();
  wireSendBar();
  wirePresets();
  wireTags();
  wireFeed();

  try {
    await loadPresetList();
    await loadAccounts();
    await loadFeedStatus();
    await maybeAutoCheck();
    const first = htmail.presets.find((p) => p.id === "builtin:cold-outreach")
      || htmail.presets[0];
    if (first) await loadPreset(first.id);
  } catch (err) {
    setStatus(err.message, "error");
  }
}
