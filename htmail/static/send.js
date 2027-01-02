/* Send bar, attachments, and the accounts sheet. */

// messageId is the draft's identity. Minted by the server the first time
// details or send runs, then carried on every request, so the id details
// shows is the id that goes out. A real send ends the draft. It travels
// with messageAccount and messageFrom, the account and address the server
// minted it for, and the server mints a new one if the send uses another
// account or that account no longer sends as that address: only the server
// knows, since this page's account list can be stale.
const state = { accounts: [], providers: {}, storageMode: "file",
                attachments: [], messageId: null, messageFrom: null,
                messageAccount: null };

function currentAccountId() {
  return document.getElementById("account-select").value;
}

function sendOptions() {
  const value = (id) => document.getElementById(id).value.trim();
  return {
    to: value("to"),
    cc: value("cc"),
    bcc: value("bcc"),
    subject: document.getElementById("subject").value,
    reply_to: value("reply-to"),
    in_reply_to: value("in-reply-to"),
    // The parent's own chain. The server appends the parent, so a thread
    // keeps its whole ancestry rather than only the last hop.
    references: value("references").split(/[\s,]+/).filter(Boolean),
    message_id: state.messageId || undefined,
    message_from: state.messageFrom || undefined,
    message_account: state.messageAccount || undefined,
  };
}

function sendPayload(overrides = {}) {
  return {
    document: htmail.doc,
    account_id: currentAccountId(),
    options: { ...sendOptions(), ...overrides },
    attachments: state.attachments,
    inline_images: [],
  };
}

function checkThreadSubject() {
  const note = document.getElementById("thread-note");
  const replying = document.getElementById("in-reply-to").value.trim();
  const subject = document.getElementById("subject").value.trim();
  const missing = replying && !subject.toLowerCase().startsWith("re:");
  note.hidden = !missing;
  // Carried over from send-email.py: without the prefix some clients split
  // the reply into a new conversation and the thread loses its history.
  note.textContent = missing
    ? "This is a reply but the subject has no \"Re:\" prefix. Some clients "
      + "will split it into a new conversation."
    : "";
}

/* ---------- attachments ---------- */

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`Could not read ${file.name}`));
    reader.onload = () => resolve({
      filename: file.name,
      content_type: file.type || "application/octet-stream",
      data: String(reader.result).split(",")[1],
      size: file.size,
    });
    reader.readAsDataURL(file);
  });
}

async function onAttachmentsPicked(event) {
  try {
    state.attachments = await Promise.all(
      Array.from(event.target.files).map(readFile));
  } catch (err) {
    setStatus(err.message, "error");
    return;
  }
  const note = document.getElementById("attach-note");
  const total = state.attachments.reduce((sum, a) => sum + a.size, 0);
  const mb = total / 1024 / 1024;
  note.hidden = state.attachments.length === 0;
  note.className = mb > 20 ? "note note-warn" : "note";
  note.textContent = state.attachments.length
    ? `${state.attachments.length} file(s), ${mb.toFixed(1)}MB total`
      + (mb > 20 ? " -- over 20MB, many servers will refuse this." : "")
    : "";
}

/* ---------- actions ---------- */

function describeTree(node, depth = 1) {
  const pad = "  ".repeat(depth);
  const extras = [node.filename, node.size === undefined ? null
    : `${node.size.toLocaleString()} bytes`].filter(Boolean);
  const line = `${pad}${node.type}${extras.length ? `  (${extras.join(", ")})` : ""}`;
  return [line, ...(node.children || []).map((c) => describeTree(c, depth + 1))]
    .join("\n");
}

function describeDetails(details) {
  const headers = details.header_lines
    .map(([k, v]) => `${k}: ${v}`).join("\n");
  const bcc = details.bcc
    ? `\n\nBcc (delivered, but not in the headers): ${details.bcc}` : "";
  return `${headers}${bcc}\n\nRecipients  ${details.recipients.join(", ")}`
    + `\n\nParts\n${describeTree(details.tree)}\n\n`
    + `Size  ${details.size.toLocaleString()} bytes, as sent. The Date is `
    + "stamped again at the moment of sending.";
}

async function showDetails() {
  try {
    await previewCaughtUp();
    const details = await api("/api/message/details", {
      method: "POST", body: JSON.stringify(sendPayload()),
    });
    // Both from the reply, so an account switched while the request was
    // out cannot be credited with this id.
    state.messageId = details.message_id;
    state.messageFrom = details.message_from;
    state.messageAccount = details.message_account;
    document.getElementById("details-body").textContent =
      describeDetails(details);
    document.getElementById("details-dialog").showModal();
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function doSend(overrides, label) {
  const button = document.getElementById("send-btn");
  button.disabled = true;
  try {
    setStatus("Waiting for the preview to catch up...");
    await previewCaughtUp();
    setStatus(`${label}...`);
    const result = await api("/api/send", {
      method: "POST", body: JSON.stringify(sendPayload(overrides)),
    });
    if (!("to" in overrides)) state.messageId = null;  // the draft is spent
    const sent = `Sent to ${result.to}, ${result.size.toLocaleString()} bytes. `
                 + `Message-ID ${result.message_id}`;
    if (result.refused && result.refused.length) {
      // Everyone else has it, so this is a send, not a failure to retry.
      setStatus(`${sent}. The server refused: ${result.refused.join(", ")}`,
                "error");
    } else {
      setStatus(sent, "good");
    }
  } catch (err) {
    keepMaybeDeliveredId(err.body, overrides);
    setStatus(err.message, "error");
  }
  button.disabled = false;
}

// The server may already have delivered it, so a resend of this draft has
// to go out under the same Message-ID for a recipient's mail system to
// recognise the copy. A test send never touches the draft's id.
function keepMaybeDeliveredId(body, overrides) {
  if (!body || !body.maybe_delivered || !body.message_id) return;
  if ("to" in overrides) return;
  state.messageId = body.message_id;
  state.messageFrom = body.message_from;
  state.messageAccount = body.message_account;
}

function sendToSelf() {
  const account = state.accounts.find((a) => a.id === currentAccountId());
  if (!account) {
    setStatus("Add an account before sending", "error");
    return;
  }
  // A fresh id for the test: sharing the draft's id would let the recipient's
  // copy and your test copy be deduplicated as one message.
  // "To myself" is all of the recipients: the draft's Cc and Bcc go empty for
  // this one send, and the fields keep what was typed.
  doSend({ to: account.from_addr, cc: "", bcc: "", message_id: undefined },
         "Sending test");
}

/* ---------- accounts ---------- */

async function loadAccounts() {
  const data = await api("/api/accounts");
  state.accounts = data.accounts;
  state.providers = data.providers;
  state.storageMode = data.storage_mode;

  const select = document.getElementById("account-select");
  const chosen = select.value;
  select.textContent = "";
  if (!state.accounts.length) {
    const option = document.createElement("option");
    option.textContent = "No account yet";
    option.value = "";
    select.append(option);
  }
  for (const account of state.accounts) {
    const option = document.createElement("option");
    option.value = account.id;
    option.textContent = account.label;
    select.append(option);
  }
  // Else From goes back to the first account, and the next email with it.
  if (state.accounts.some(({ id }) => id === chosen)) select.value = chosen;

  const banner = document.getElementById("storage-banner");
  banner.hidden = state.storageMode !== "file";
  if (state.storageMode === "file") {
    banner.textContent = "Passwords are stored in plain text in "
      + "~/.htmail/accounts.json. Run \"pip install keyring\" and re-save the "
      + "account to move them into your operating system's keychain.";
  }
  showUnremovedEntries(data.unremoved_keychain_entries || []);
  renderAccountList();
  fillProviders();
}

// Old keychain entries htmail gave up deleting. Each still holds a password
// no account uses, so the user is told where to remove it by hand.
function showUnremovedEntries(names) {
  const banner = document.getElementById("keychain-banner");
  banner.hidden = !names.length;
  if (!names.length) return;
  const one = names.length === 1;
  banner.textContent = `htmail could not delete ${one ? "an old keychain "
    + "entry" : `${names.length} old keychain entries`} under the service `
    + `"htmail": ${names.join(", ")}. ${one ? "It holds a password" : "They "
    + "hold passwords"} no account uses. Remove ${one ? "it" : "them"} in `
    + "your keychain app (Keychain Access on macOS, Credential Manager on "
    + "Windows).";
}

function fillProviders() {
  const select = document.getElementById("acct-provider");
  if (select.options.length) return;
  for (const [key, spec] of Object.entries(state.providers)) {
    const option = document.createElement("option");
    option.value = key;
    option.textContent = spec.label;
    select.append(option);
  }
  select.value = "custom";
  select.addEventListener("change", () => {
    const spec = state.providers[select.value];
    if (!spec) return;
    document.getElementById("acct-host").value = spec.host;
    document.getElementById("acct-port").value = spec.port;
    document.getElementById("acct-security").value = spec.security;
    if (!document.getElementById("acct-label").value) {
      document.getElementById("acct-label").value = spec.label;
    }
  });
}

function renderAccountList() {
  const list = document.getElementById("account-list");
  list.textContent = "";
  if (!state.accounts.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No accounts yet. Add one below to start sending.";
    list.append(empty);
    return;
  }
  for (const account of state.accounts) {
    const row = document.createElement("div");
    row.className = "account-row";
    const name = document.createElement("strong");
    name.textContent = account.label;
    const host = document.createElement("span");
    host.className = "account-host";
    host.textContent = `${account.host}:${account.port} · ${account.from_addr}`;
    const spacer = document.createElement("span");
    spacer.className = "spacer";

    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "ghost-btn";
    edit.textContent = "Edit";
    edit.addEventListener("click", () => fillAccountForm(account));

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ghost-btn";
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      if (!confirm(`Delete the account "${account.label}"?`)) return;
      try {
        // With the revision listed, so an account changed in the other
        // front end since is not deleted unseen.
        await api(`/api/accounts/${account.id}?revision=${account.revision}`,
                  { method: "DELETE" });
      } catch (err) {
        setAccountStatus(err.message, "error");
      }
      await loadAccounts();
    });

    row.append(name, host, spacer, edit, remove);
    list.append(row);
  }
}

// Switching mode moves the port only when it still holds the other mode's
// usual number, so a deliberately unusual port is left alone.
const USUAL_PORT = { starttls: 587, tls: 465 };

function onSecurityChanged() {
  const port = document.getElementById("acct-port");
  const mode = document.getElementById("acct-security").value;
  const usual = Object.values(USUAL_PORT).map(String);
  if (USUAL_PORT[mode] && usual.includes(port.value)) {
    port.value = USUAL_PORT[mode];
  }
}

function securityOf(account) {
  if (account.security) return account.security;
  return account.use_starttls === false ? "none" : "starttls";
}

// The form as it was last filled, to tell whether it has unsaved changes.
let formAsFilled = "";

function fillAccountForm(account = {}) {
  const set = (id, value) => { document.getElementById(id).value = value ?? ""; };
  set("acct-id", account.id);
  // Sent back with the save, so a save from a view the other front end
  // has since changed is refused instead of undoing that change.
  set("acct-revision", account.revision);
  set("acct-label", account.label);
  set("acct-host", account.host);
  set("acct-port", account.port || 587);
  set("acct-security", securityOf(account));
  set("acct-user", account.user);
  set("acct-from", account.from_addr);
  set("acct-display", account.display_name);
  set("acct-password", "");
  // Else picking the provider of the last account again would do nothing.
  set("acct-provider", "custom");
  formAsFilled = JSON.stringify(accountFromForm());
}

function accountFromForm() {
  const value = (id) => document.getElementById(id).value.trim();
  return {
    id: value("acct-id") || undefined,
    revision: value("acct-revision")
      ? Number(value("acct-revision")) : undefined,
    label: value("acct-label"),
    host: value("acct-host"),
    port: Number(value("acct-port")),
    user: value("acct-user"),
    from_addr: value("acct-from"),
    display_name: value("acct-display"),
    security: document.getElementById("acct-security").value,
    password: document.getElementById("acct-password").value || undefined,
  };
}

function setAccountStatus(message, kind = "") {
  const el = document.getElementById("acct-status");
  el.textContent = message;
  el.className = kind ? `status is-${kind}` : "status";
}

// Where the password just went, from the server's answer: "keyring", "file",
// or null when the form left the stored password as it was. Only the file
// case had any message before, in the banner, so with the keychain nothing
// said where the password went.
const PASSWORD_WENT = {
  keyring: "The password is in your system keychain.",
  file: "The password is in ~/.htmail/accounts.json, which only your user "
        + "account can read.",
};

function savedMessage(passwordStorage) {
  const where = PASSWORD_WENT[passwordStorage];
  return where ? `Account saved. ${where}` : "Account saved";
}

async function saveAccount(event) {
  event.preventDefault();
  try {
    const result = await api("/api/accounts", {
      method: "POST", body: JSON.stringify(accountFromForm()),
    });
    await loadAccounts();
    fillAccountForm();
    if (result.warning) {
      setAccountStatus(`Account saved. ${result.warning}`, "error");
    } else {
      setAccountStatus(savedMessage(result.password_storage), "good");
    }
  } catch (err) {
    setAccountStatus(err.message, "error");
  }
}

async function testAccount() {
  const id = document.getElementById("acct-id").value;
  if (!id) {
    setAccountStatus("Save the account first, then test it", "error");
    return;
  }
  // htmail tests what it has saved, not what is in the form.
  if (JSON.stringify(accountFromForm()) !== formAsFilled) {
    setAccountStatus("Save your changes first, then test the connection",
                     "error");
    return;
  }
  setAccountStatus("Connecting...");
  try {
    await api(`/api/accounts/${id}/test`, { method: "POST" });
    setAccountStatus("Connected and signed in", "good");
  } catch (err) {
    setAccountStatus(err.message, "error");
  }
}

/* ---------- wiring ---------- */

function wireSendBar() {
  document.getElementById("more-toggle").addEventListener("click", (e) => {
    const more = document.getElementById("more");
    more.hidden = !more.hidden;
    e.target.setAttribute("aria-expanded", String(!more.hidden));
  });

  document.getElementById("attachments")
    .addEventListener("change", onAttachmentsPicked);
  document.getElementById("in-reply-to")
    .addEventListener("input", checkThreadSubject);
  document.getElementById("subject")
    .addEventListener("input", checkThreadSubject);

  document.getElementById("details-btn").addEventListener("click", showDetails);
  document.getElementById("test-btn").addEventListener("click", sendToSelf);
  document.getElementById("send-btn")
    .addEventListener("click", () => doSend({}, "Sending"));

  document.getElementById("accounts-open").addEventListener("click", () => {
    document.getElementById("accounts-dialog").showModal();
  });
  document.getElementById("account-form")
    .addEventListener("submit", saveAccount);
  document.getElementById("acct-test").addEventListener("click", testAccount);
  document.getElementById("acct-security")
    .addEventListener("change", onSecurityChanged);
  document.getElementById("acct-cancel").addEventListener("click", () => {
    fillAccountForm();
    setAccountStatus("");
  });
}
