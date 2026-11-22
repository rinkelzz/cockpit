"use strict";
// Cockpit: Übersicht, ntfy-Nachrichten, GitHub-Issues, Verbindungen (pro Benutzer).
// Nutzt Hilfen aus app.js: $, $$, api, esc, state, okMsg, showTab.

const ck = {
  ov: null,
  msgs: [], mf: { topic: "", unread: false, prio: 1, q: "" }, msgMore: false,
  issues: [], labels: [], f: { state: "open", repo: "", label: "", q: "" }, sel: null, detail: null,
  topics: [], account: null, editTopic: null,
  timer: null,
};
const POLL_MS = 15000;

// ---------- kleine Hilfen ----------
function fmtTs(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const hm = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return hm;
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return "gestern " + hm;
  return d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" }) + " " + hm;
}
function ago(iso) {
  if (!iso) return "–";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return "gerade eben";
  if (s < 3600) return `vor ${Math.round(s / 60)} Min.`;
  if (s < 86400) return `vor ${Math.round(s / 3600)} Std.`;
  const d = Math.round(s / 86400);
  if (d === 1) return "gestern";
  if (d < 30) return `vor ${d} Tagen`;
  return new Date(iso).toLocaleDateString("de-DE");
}
function labelChip(lb) {
  const c = /^[0-9a-f]{6}$/i.test(lb.color || "") ? lb.color : "ededed";
  const r = parseInt(c.slice(0, 2), 16), g = parseInt(c.slice(2, 4), 16), b = parseInt(c.slice(4, 6), 16);
  const ink = (r * 299 + g * 587 + b * 114) / 1000 > 150 ? "#1f2328" : "#ffffff";
  return `<span class="lbl" style="background:#${c};color:${ink}">${esc(lb.name)}</span>`;
}
const PRIO_NAME = { 5: "dringend", 4: "hoch", 3: "normal", 2: "niedrig", 1: "minimal" };
const safeUrl = (u) => /^https?:\/\//i.test(u || "") ? u : "";
const typing = () => { const a = document.activeElement; return a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName); };

function msgHtml(m, actions) {
  const tags = (m.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join(" ");
  const click = safeUrl(m.click), att = safeUrl(m.attach_url);
  return `<div class="msg ${m.read ? "" : "unread"}" data-mid="${m.id}">
    <div class="prio p${m.priority}" title="Priorität: ${PRIO_NAME[m.priority] || m.priority}"></div>
    <div class="body"><div class="t">${esc(m.title || m.message.split("\n")[0])}</div>
      ${m.title ? `<div class="m">${esc(m.message)}</div>` : (m.message.includes("\n") ? `<div class="m">${esc(m.message.split("\n").slice(1).join("\n"))}</div>` : "")}
      ${actions ? `<div class="acts">${tags}
        ${click ? `<a href="${esc(click)}" target="_blank" rel="noopener noreferrer">Öffnen ↗</a>` : ""}
        ${att ? `<a href="${esc(att)}" target="_blank" rel="noopener noreferrer">📎 ${esc(m.attach_name || "Anhang")}</a>` : ""}
        <button data-mread="${m.id}" data-v="${m.read ? 0 : 1}">${m.read ? "als ungelesen" : "gelesen"}</button>
        <button data-mdel="${m.id}">löschen</button></div>` : ""}</div>
    <div class="meta">${fmtTs(m.ts)}<br><span class="tag"><i style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${esc(m.color)};margin-right:4px"></i>${esc(m.topic)}</span></div>
  </div>`;
}

// ---------- Start, Abzeichen, Aktualisierung ----------
async function refreshOverview() {
  try { ck.ov = await api("overview"); } catch (e) { return; }
  const n = ck.ov.ntfy.unread, g = ck.ov.github.unseen;
  $("ntfyBadge").textContent = n; $("ntfyBadge").classList.toggle("hidden", !n);
  $("ghBadge").textContent = g; $("ghBadge").classList.toggle("hidden", !g);
}
window.cockpitStart = function () {
  refreshOverview();
  clearInterval(ck.timer);
  ck.timer = setInterval(async () => {
    if (document.hidden || !state.me) return;
    const before = ck.ov ? ck.ov.ntfy.latest.map(m => m.id).join() + "|" + ck.ov.github.unseen + "|" + ck.ov.ntfy.unread : "";
    await refreshOverview();
    const after = ck.ov ? ck.ov.ntfy.latest.map(m => m.id).join() + "|" + ck.ov.github.unseen + "|" + ck.ov.ntfy.unread : "";
    if (before === after || typing()) return;
    if (state.tab === "start") renderStart();
    if (state.tab === "ntfy") loadMessages().catch(() => {});
  }, POLL_MS);
};
window.docShow = async function (name) {
  if (name === "start") { await refreshOverview(); renderStart(); }
  if (name === "ntfy") await showNtfy();
  if (name === "issues") await showIssues();
  if (name === "quellen") await showQuellen();
};

// ---------- Übersicht ----------
function renderStart() {
  const ov = ck.ov; if (!ov) return;
  const n = ov.ntfy, g = ov.github;
  const connected = n.topics.some(t => t.status === "verbunden");
  const empty = !n.topics.length && !g.token_set;
  $("startMain").innerHTML = `
    <div class="ptitle"><h2>Übersicht</h2>
      ${n.topics.length ? `<span class="live ${connected ? "" : "off"}">${connected ? "live" : "nicht verbunden"}</span>` : ""}</div>
    ${empty ? `<section class="card"><h2>Willkommen im Cockpit 👋</h2>
      <p>Hier laufen deine <b>ntfy-Push-Nachrichten</b> und die <b>GitHub-Issues</b> deiner Repos zusammen. Jeder Benutzer hat sein eigenes Cockpit.</p>
      <button class="primary" data-go="quellen">🔌 Verbindungen einrichten</button></section>` : ""}
    <div class="kpis">
      <div class="card kpi" data-go="ntfy"><b>${n.unread}</b><span>ungelesene ntfy-Nachrichten</span></div>
      <div class="card kpi" data-go="issues"><b>${g.open}</b><span>offene Issues</span></div>
      <div class="card kpi" data-go="issues"><b>${g.new_24h}</b><span>neue Issues seit gestern</span></div>
      <div class="card kpi" data-go="quellen"><b>${g.repos.length}</b><span>Repos im Blick</span></div>
    </div>
    <div class="two">
      <section class="card"><div class="ctitle"><h2>Neueste ntfy-Nachrichten</h2><a href="#ntfy" data-go="ntfy">alle →</a></div>
        ${n.latest.length ? n.latest.map(m => msgHtml(m, false)).join("") :
          `<p class="muted">${n.topics.length ? "Noch keine Nachrichten empfangen." : "Noch kein Topic eingerichtet."}</p>`}</section>
      <section class="card"><div class="ctitle"><h2>Offene Issues pro Repo</h2><a href="#issues" data-go="issues">alle →</a></div>
        ${g.repos.length ? `<table><thead><tr><th>Repo</th><th class="num">offen</th><th class="num">neu</th><th>zuletzt</th></tr></thead><tbody>` +
          g.repos.map(r => `<tr data-repo="${r.id}" style="cursor:pointer"><td>${esc(r.full_name.split("/")[1] || r.full_name)}
              ${r.error ? ' <span class="tag bad" title="' + esc(r.error) + '">Fehler</span>' : ""}</td>
            <td class="num">${r.open}</td><td class="num">${r.unseen ? `<span class="nbadge">${r.unseen}</span>` : "–"}</td>
            <td>${ago(r.last_update)}</td></tr>`).join("") + "</tbody></table>"
          : `<p class="muted">${g.token_set ? "Noch keine Repos ausgewählt." : "Noch kein GitHub-Token eingetragen."}</p>`}
        ${g.last_error ? `<p class="err small">${esc(g.last_error)}</p>` : ""}</section>
    </div>`;
  $$("#startMain [data-go]").forEach(el => el.onclick = (e) => { e.preventDefault(); showTab(el.dataset.go); });
  $$("#startMain [data-repo]").forEach(el => el.onclick = () => { ck.f.repo = el.dataset.repo; showTab("issues"); });
}

// ---------- ntfy ----------
async function showNtfy() {
  ck.topics = await api("ntfy/topics");
  renderNtfyFrame();
  await loadMessages();
}
function renderNtfyFrame() {
  const t = ck.topics, f = ck.mf;
  const total = t.reduce((a, x) => a + x.total, 0);
  const st = t.length ? (t.every(x => x.status === "verbunden") ? '<span class="live">verbunden</span>'
    : `<span class="live off">${esc(t.find(x => x.status !== "verbunden").status || "verbindet …")}</span>`) : "";
  $("ntfyMain").innerHTML = `
    <div class="ptitle"><h2>ntfy-Nachrichten</h2>${st}</div>
    ${t.length ? "" : `<section class="card"><p>Noch kein Topic eingerichtet.</p><button class="primary" id="nGo">🔌 Topic hinzufügen</button></section>`}
    <div class="chips"><button class="chip ${f.topic ? "" : "on"}" data-topic="">Alle (${total})</button>
      ${t.map(x => `<button class="chip ${String(f.topic) === String(x.id) ? "on" : ""}" data-topic="${x.id}"><i style="background:${esc(x.color)}"></i>${esc(x.name)} (${x.total})</button>`).join("")}</div>
    <div class="filters">
      <input type="search" id="nQ" placeholder="Nachrichten durchsuchen …" value="${esc(f.q)}">
      <select id="nPrio"><option value="1">alle Prioritäten</option><option value="4">nur hoch und dringend</option><option value="5">nur dringend</option></select>
      <select id="nUnread"><option value="">alle</option><option value="1">nur ungelesen</option></select>
      <button id="nAllRead">Alle als gelesen</button>
      <button id="nDelRead" class="danger" title="Gelesene Nachrichten im Cockpit löschen">Gelesene löschen</button>
    </div>
    <section class="card" id="nList"></section>
    <p class="muted small">Farbbalken = Priorität (rot dringend, orange hoch, blau normal, grau niedrig). Nachrichten bleiben im Cockpit gespeichert,
      auch wenn der ntfy-Server sie verwirft (ntfy.sh nach etwa 12 Stunden).</p>
    <div class="err" id="nErr"></div>`;
  $("nPrio").value = String(f.prio); $("nUnread").value = f.unread ? "1" : "";
  if ($("nGo")) $("nGo").onclick = () => showTab("quellen");
  $$("#ntfyMain [data-topic]").forEach(b => b.onclick = () => { f.topic = b.dataset.topic; renderNtfyFrame(); loadMessages(); });
  let tmr;
  $("nQ").oninput = () => { clearTimeout(tmr); tmr = setTimeout(() => { f.q = $("nQ").value.trim(); loadMessages(); }, 250); };
  $("nPrio").onchange = () => { f.prio = Number($("nPrio").value); loadMessages(); };
  $("nUnread").onchange = () => { f.unread = !!$("nUnread").value; loadMessages(); };
  $("nAllRead").onclick = async () => {
    await api("ntfy/messages/read", { method: "POST", body: { topic_id: f.topic ? Number(f.topic) : null } });
    await loadMessages(); refreshOverview();
  };
  $("nDelRead").onclick = async () => {
    if (!confirm("Alle gelesenen Nachrichten" + (f.topic ? " dieses Topics" : "") + " im Cockpit löschen?")) return;
    const r = await api("ntfy/messages/delete-read" + (f.topic ? "?topic_id=" + f.topic : ""), { method: "POST" });
    okMsg($("nErr"), `${r.deleted} gelöscht.`); showNtfy();
  };
}
async function loadMessages(more) {
  const f = ck.mf, p = new URLSearchParams();
  if (f.topic) p.set("topic_id", f.topic);
  if (f.unread) p.set("unread", "true");
  if (f.prio > 1) p.set("min_priority", f.prio);
  if (f.q) p.set("q", f.q);
  p.set("limit", 100);
  if (more && ck.msgs.length) p.set("before_id", ck.msgs[ck.msgs.length - 1].id);
  const rows = await api("ntfy/messages?" + p.toString());
  ck.msgs = more ? ck.msgs.concat(rows) : rows;
  ck.msgMore = rows.length === 100;
  const box = $("nList"); if (!box) return;
  box.innerHTML = ck.msgs.length ? ck.msgs.map(m => msgHtml(m, true)).join("") + (ck.msgMore ? '<p><button id="nMore">Ältere laden</button></p>' : "")
    : '<p class="muted">Keine Nachrichten für diese Auswahl.</p>';
  if ($("nMore")) $("nMore").onclick = () => loadMessages(true);
  $$("#nList [data-mread]").forEach(b => b.onclick = async () => {
    await api("ntfy/messages/read", { method: "POST", body: { ids: [Number(b.dataset.mread)], read: b.dataset.v === "1" } });
    const m = ck.msgs.find(x => x.id === Number(b.dataset.mread)); if (m) m.read = b.dataset.v === "1";
    loadMessages(); refreshOverview();
  });
  $$("#nList [data-mdel]").forEach(b => b.onclick = async () => {
    await api("ntfy/messages/" + b.dataset.mdel, { method: "DELETE" });
    ck.msgs = ck.msgs.filter(x => x.id !== Number(b.dataset.mdel));
    b.closest(".msg").remove(); refreshOverview();
  });
  // Klick auf eine ungelesene Nachricht = gelesen
  $$("#nList .msg.unread .body").forEach(el => el.addEventListener("click", async (e) => {
    if (e.target.closest("a,button")) return;
    const id = Number(el.closest(".msg").dataset.mid);
    await api("ntfy/messages/read", { method: "POST", body: { ids: [id] } });
    el.closest(".msg").classList.remove("unread"); refreshOverview();
  }));
}

// ---------- Issues ----------
async function showIssues() {
  ck.account = await api("github/account");
  renderIssuesFrame();
  await loadIssues();
}
function renderIssuesFrame() {
  const a = ck.account, f = ck.f;
  const sel = a.repos.filter(r => r.selected);
  $("issuesMain").innerHTML = `
    <div class="ptitle"><h2>GitHub-Issues</h2>
      <span class="muted small">${a.last_sync ? "Abgleich " + ago(a.last_sync) : "noch kein Abgleich"} ·
        <a href="#" id="iSync">jetzt abgleichen</a></span></div>
    ${!a.token_set ? `<section class="card"><p>Noch kein GitHub-Token eingetragen.</p><button class="primary" id="iGo">🔌 GitHub verbinden</button></section>`
      : !sel.length ? `<section class="card"><p>Noch keine Repos ausgewählt.</p><button class="primary" id="iGo">🔌 Repos auswählen</button></section>` : ""}
    ${a.last_error ? `<div class="err">${esc(a.last_error)}</div>` : ""}
    <div class="filters">
      <select id="iRepo"><option value="">alle Repos</option>${sel.map(r => `<option value="${r.id}">${esc(r.full_name)}</option>`).join("")}</select>
      <select id="iState"><option value="open">offen</option><option value="closed">geschlossen</option><option value="all">alle</option></select>
      <select id="iLabel"><option value="">alle Labels</option></select>
      <input type="search" id="iQ" placeholder="Titel, Autor oder #Nummer …" value="${esc(f.q)}">
    </div>
    <div class="split">
      <section class="card ilist" id="iList"></section>
      <section class="card idetail" id="iDetail"><p class="muted">Links ein Issue auswählen.</p></section>
    </div>
    <div class="err" id="iErr"></div>`;
  if ($("iGo")) $("iGo").onclick = () => showTab("quellen");
  $("iRepo").value = f.repo; $("iState").value = f.state;
  $("iRepo").onchange = () => { f.repo = $("iRepo").value; loadIssues(); };
  $("iState").onchange = () => { f.state = $("iState").value; loadIssues(); };
  $("iLabel").onchange = () => { f.label = $("iLabel").value; loadIssues(); };
  let tmr;
  $("iQ").oninput = () => { clearTimeout(tmr); tmr = setTimeout(() => { f.q = $("iQ").value.trim(); loadIssues(); }, 250); };
  $("iSync").onclick = async (e) => {
    e.preventDefault(); $("iErr").textContent = "";
    $("iSync").textContent = "gleicht ab …";
    try { const r = await api("github/sync", { method: "POST" }); if (r.errors.length) $("iErr").textContent = r.errors.join(" · "); }
    catch (err) { $("iErr").textContent = err.message; }
    ck.account = await api("github/account"); renderIssuesFrame(); await loadIssues(); refreshOverview();
  };
}
async function loadIssues() {
  const f = ck.f, p = new URLSearchParams({ state: f.state });
  if (f.repo) p.set("repo_id", f.repo);
  if (f.label) p.set("label", f.label);
  if (f.q) p.set("q", f.q);
  const r = await api("github/issues?" + p.toString());
  ck.issues = r.issues;
  $("iLabel").innerHTML = '<option value="">alle Labels</option>' + r.labels.map(l => `<option>${esc(l)}</option>`).join("");
  $("iLabel").value = f.label;
  $("iList").innerHTML = ck.issues.length ? ck.issues.map(i => `
    <div class="irow ${i.unseen ? "unseen" : ""} ${ck.sel === i.id ? "on" : ""}" data-iid="${i.id}">
      <span class="nr">#${i.number}</span>
      <span><span class="ti">${esc(i.title)}</span><br><span class="rp">${esc(i.repo.split("/")[1] || i.repo)}</span>
        ${i.labels.map(labelChip).join("")}${i.state === "closed" ? ' <span class="state closed">geschlossen</span>' : ""}</span>
      <span class="cm" title="Kommentare">💬 ${i.comments}</span><span class="up">${ago(i.updated_at)}</span>
    </div>`).join("") : '<p class="muted" style="padding:14px">Keine Issues für diese Auswahl. 🎉</p>';
  $$("#iList [data-iid]").forEach(el => el.onclick = () => openIssue(Number(el.dataset.iid)));
  if (ck.sel && ck.issues.some(i => i.id === ck.sel) && !ck.detail) openIssue(ck.sel);
}
async function openIssue(id) {
  ck.sel = id;
  $$("#iList .irow").forEach(r => r.classList.toggle("on", Number(r.dataset.iid) === id));
  $("iDetail").innerHTML = '<p class="muted">Lädt …</p>';
  try { ck.detail = await api("github/issues/" + id); }
  catch (e) { $("iDetail").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const row = $(`iList`).querySelector(`[data-iid="${id}"]`); if (row) row.classList.remove("unseen");
  renderDetail(); refreshOverview();
}
function renderDetail(labelEdit) {
  const d = ck.detail;
  const open = d.state === "open";
  $("iDetail").innerHTML = `
    <div><h3>#${d.number} ${esc(d.title)}</h3>
      <div class="muted small">${esc(d.repo)} · geöffnet von ${esc(d.author)} · ${ago(d.created_at)} ·
        <a href="${esc(safeUrl(d.html_url))}" target="_blank" rel="noopener noreferrer">auf GitHub ↗</a></div></div>
    <div class="row"><span class="state ${d.state}">${open ? "offen" : "geschlossen"}</span>${d.labels.map(labelChip).join("")}
      ${d.can_push ? '<button class="mini" id="dLab">Labels bearbeiten</button>' : ""}</div>
    <div id="dLabBox"></div>
    ${d.body ? `<div class="cmt"><div class="h">${esc(d.author)} · ${ago(d.created_at)}</div><div class="b">${esc(d.body)}</div></div>` : ""}
    ${d.comment_list.map(c => `<div class="cmt"><div class="h">${esc(c.author)} · ${ago(c.created_at)}</div><div class="b">${esc(c.body)}</div></div>`).join("")}
    ${d.comments_error ? `<p class="err small">Kommentare: ${esc(d.comments_error)}</p>` : ""}
    <textarea id="dBody" placeholder="Antwort schreiben … (Markdown)"></textarea>
    <div class="row">
      <button class="primary" id="dSend">Kommentieren</button>
      ${open && d.can_push ? '<button id="dSendClose">Kommentieren &amp; schließen</button>' : ""}
      ${d.can_push ? (open ? `<button class="danger" id="dClose">Schließen</button>
          <select id="dReason" title="Grund"><option value="completed">erledigt</option><option value="not_planned">nicht geplant</option></select>`
        : '<button id="dReopen">Wieder öffnen</button>') : '<span class="muted small">Schließen und Labels nur mit Schreibrechten am Repo.</span>'}
    </div>
    <div class="err" id="dErr"></div>`;
  const busy = (on) => $$("#iDetail button").forEach(b => { b.disabled = on; });
  const act = async (fn, msg) => {
    $("dErr").textContent = ""; busy(true);
    try { ck.detail = await fn(); renderDetail(); okMsg($("dErr"), msg); loadIssues(); refreshOverview(); }
    catch (e) { $("dErr").textContent = e.message; busy(false); }
  };
  const body = () => $("dBody").value.trim();
  $("dSend").onclick = () => body() ? act(() => api(`github/issues/${d.id}/comment`, { method: "POST", body: { body: body() } }), "Kommentar gesendet.")
    : ($("dErr").textContent = "Bitte zuerst eine Antwort schreiben.");
  if ($("dSendClose")) $("dSendClose").onclick = () => body() ? act(() => api(`github/issues/${d.id}/comment`, { method: "POST", body: { body: body(), close: true } }), "Kommentiert und geschlossen.")
    : ($("dErr").textContent = "Bitte zuerst eine Antwort schreiben.");
  if ($("dClose")) $("dClose").onclick = () => confirm(`#${d.number} schließen?`) &&
    act(() => api(`github/issues/${d.id}/state`, { method: "POST", body: { state: "closed", reason: $("dReason").value } }), "Geschlossen.");
  if ($("dReopen")) $("dReopen").onclick = () => act(() => api(`github/issues/${d.id}/state`, { method: "POST", body: { state: "open" } }), "Wieder geöffnet.");
  if ($("dLab")) $("dLab").onclick = async () => {
    const box = $("dLabBox"); box.innerHTML = '<span class="muted small">Labels werden geladen …</span>';
    try {
      const all = await api(`github/issues/${d.id}/labels`);
      const have = new Set(d.labels.map(l => l.name));
      box.innerHTML = `<div class="hint"><div class="labpick">${all.map(l => `<label><input type="checkbox" value="${esc(l.name)}" ${have.has(l.name) ? "checked" : ""}>${labelChip(l)}</label>`).join("") || '<span class="muted">Dieses Repo hat keine Labels.</span>'}</div>
        <div class="row" style="margin-top:8px"><button class="mini primary" id="dLabSave">Labels speichern</button><button class="mini" id="dLabX">Abbrechen</button></div></div>`;
      $("dLabX").onclick = () => { box.innerHTML = ""; };
      $("dLabSave").onclick = () => act(() => api(`github/issues/${d.id}/labels`, { method: "PUT",
        body: { labels: $$("#dLabBox input:checked").map(c => c.value) } }), "Labels gespeichert.");
    } catch (e) { box.innerHTML = `<p class="err small">${esc(e.message)}</p>`; }
  };
}

// ---------- Verbindungen ----------
async function showQuellen() {
  [ck.topics, ck.account] = await Promise.all([api("ntfy/topics"), api("github/account")]);
  renderQuellen();
}
function topicForm(t) {
  t = t || { server: "https://ntfy.sh", name: "", color: "#2b6cb0", auth: "none", auth_user: "" };
  return `<div class="hint" id="tForm"><div class="fgrid">
      <label>Server <input id="tfServer" value="${esc(t.server)}" placeholder="https://ntfy.sh"></label>
      <label>Topic ${t.id ? '<span class="muted">(leer = unverändert)</span>' : ""}
        <input id="tfTopic" type="password" autocomplete="off" placeholder="${t.id ? esc(t.topic_masked) : "Name oder Adresse aus der ntfy-App"}"></label>
      <label>Anzeigename <input id="tfName" value="${esc(t.name)}" maxlength="60" placeholder="z. B. Blog"></label>
      <label>Farbe <input id="tfColor" type="color" value="${esc(t.color)}" style="height:38px;padding:2px"></label>
      <label>Anmeldung <select id="tfAuth"><option value="none">keine (öffentlicher Server)</option>
        <option value="token">Access-Token</option><option value="basic">Benutzer + Passwort</option></select></label>
      <label id="tfUserW">Benutzer <input id="tfUser" value="${esc(t.auth_user)}" autocomplete="off"></label>
      <label id="tfSecW"><span id="tfSecL">Token</span> <input id="tfSecret" type="password" autocomplete="new-password"
        placeholder="${t.secret_set ? "gespeichert – leer = unverändert" : ""}"></label>
    </div>
    <div class="row" style="margin-top:10px"><button class="primary" id="tfSave">${t.id ? "Speichern" : "Topic hinzufügen"}</button>
      <button id="tfCancel">Abbrechen</button></div>
    <p class="muted small" style="margin-bottom:0">Den Topic-Namen findest du in der ntfy-App unter „Subscribed topics“, z. B. <code>ntfy.sh/mein-topic-x7k2</code> –
      du kannst die ganze Zeile einfügen. Er wird wie ein Passwort behandelt: verdeckt angezeigt und nicht in Sicherungen gespeichert.</p></div>`;
}
function bindTopicForm(t) {
  const authUi = () => {
    const a = $("tfAuth").value;
    $("tfUserW").classList.toggle("hidden", a !== "basic"); $("tfSecW").classList.toggle("hidden", a === "none");
    $("tfSecL").textContent = a === "basic" ? "Passwort" : "Access-Token";
  };
  $("tfAuth").value = (t && t.auth) || "none"; $("tfAuth").onchange = authUi; authUi();
  $("tfCancel").onclick = () => { ck.editTopic = null; renderQuellen(); };
  $("tfSave").onclick = async () => {
    $("qnErr").textContent = "";
    const body = { server: $("tfServer").value.trim(), name: $("tfName").value.trim(), color: $("tfColor").value,
                   auth: $("tfAuth").value, auth_user: $("tfUser").value.trim() };
    if ($("tfTopic").value.trim()) body.topic = $("tfTopic").value.trim();
    if ($("tfSecret").value) body.secret = $("tfSecret").value;
    try {
      if (t && t.id) await api("ntfy/topics/" + t.id, { method: "PATCH", body });
      else {
        const created = await api("ntfy/topics", { method: "POST", body });
        try { await api(`ntfy/topics/${created.id}/poll`, { method: "POST" }); } catch (e) { /* zeigt der Status */ }
      }
      ck.editTopic = null; await showQuellen(); refreshOverview(); okMsg($("qnErr"), "Gespeichert.");
    } catch (e) { $("qnErr").textContent = e.message; }
  };
}
function renderQuellen() {
  const t = ck.topics, a = ck.account;
  const repos = a.repos;
  $("quellenMain").innerHTML = `
    <div class="ptitle"><h2>Verbindungen</h2><span class="muted small">nur für dich – andere Benutzer haben ihre eigenen</span></div>
    <div class="two">
    <section class="card">
      <div class="ctitle"><h2>🔔 ntfy-Topics</h2>${ck.editTopic === "new" ? "" : '<button class="mini primary" id="tNew">＋ Topic</button>'}</div>
      ${ck.editTopic === "new" ? topicForm(null) : ""}
      ${t.length ? t.map(x => ck.editTopic === x.id ? topicForm(x) : `
        <div class="trow"><span class="dot" style="background:${esc(x.color)}"></span>
          <div><b>${esc(x.name)}</b> ${x.active ? "" : '<span class="tag off">pausiert</span>'}
            <div class="muted small">${esc(x.server.replace(/^https?:\/\//, ""))}/${esc(x.topic_masked || "–")} · ${x.total} Nachrichten
              ${x.auth !== "none" ? " · 🔑 " + (x.auth === "token" ? "Token" : esc(x.auth_user)) : ""}</div>
            <div class="small">${x.status === "verbunden" ? '<span class="ok">✓ verbunden</span>' : x.status ? `<span class="err">${esc(x.status)}</span>` : '<span class="muted">verbindet …</span>'}</div>
            ${x.public_server && x.guessable ? '<div class="small"><span class="tag warn">Hinweis</span> Kurzer oder leicht zu erratender Name auf einem öffentlichen Server – wer ihn errät, kann mitlesen und dir Nachrichten schicken. Besser einen langen, zufälligen Namen wählen.</div>' : ""}
          </div>
          <div class="row"><button class="mini" data-ttest="${x.id}" title="Testnachricht senden">Test</button>
            <button class="mini" data-tpoll="${x.id}" title="Jetzt abholen, was der Server noch hat">Abrufen</button>
            <button class="mini" data-tedit="${x.id}">Bearbeiten</button>
            <button class="mini" data-tpause="${x.id}">${x.active ? "Pausieren" : "Fortsetzen"}</button>
            <button class="mini danger" data-tdel="${x.id}" title="Topic und seine Nachrichten im Cockpit entfernen">🗑</button></div>
        </div>`).join("") : (ck.editTopic === "new" ? "" : '<p class="muted">Noch kein Topic. Mit „＋ Topic“ abonnierst du dieselben Nachrichten, die auch aufs Handy kommen.</p>')}
      <div class="err" id="qnErr"></div>
    </section>

    <section class="card">
      <div class="ctitle"><h2>🐙 GitHub</h2>${a.login ? `<span class="ok small">✓ angemeldet als <b>${esc(a.login)}</b></span>` : ""}</div>
      <div class="row">
        <label style="flex:1;min-width:240px">Token (fine-grained) <input id="gToken" type="password" autocomplete="new-password"
          placeholder="${a.token_set ? "gespeichert: " + esc(a.token_masked) + " – leer = unverändert" : "github_pat_…"}"></label>
        <label>&nbsp;<button class="primary" id="gSave">Speichern</button></label>
        ${a.token_set ? '<label>&nbsp;<button class="danger" id="gDel">Entfernen</button></label>' : ""}
      </div>
      <details class="small" style="margin:6px 0 10px" ${a.token_set ? "" : "open"}><summary>So bekommst du einen Token</summary>
        <ol style="padding-left:20px;margin:6px 0">
          <li>Auf GitHub: <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer">Settings → Developer settings → Fine-grained tokens → Generate new token</a>.</li>
          <li>Name z. B. „Cockpit“, Ablaufdatum nach Wunsch. Unter <b>Repository access</b> „All repositories“ oder die gewünschten Repos wählen.</li>
          <li>Unter <b>Permissions → Repository permissions</b>: <b>Issues</b> auf „Read and write“ (Metadata „Read“ setzt GitHub selbst).</li>
          <li>„Generate token“ → Token kopieren und hier einfügen. Er wird nicht mitgesichert und nie wieder angezeigt.</li>
        </ol></details>
      ${a.token_set ? `
        <div class="ctitle"><h3 style="margin:6px 0">Repos im Blick</h3><button class="mini" id="gRefresh">Liste neu laden</button></div>
        <div class="repolist">${repos.length ? repos.map(r => `<label><input type="checkbox" data-rsel="${r.id}" ${r.selected ? "checked" : ""}>
            ${esc(r.full_name)} ${r.private ? '<span class="tag">privat</span>' : ""}${r.manual ? '<span class="tag ext">hinzugefügt</span>' : ""}
            ${r.can_push ? "" : '<span class="tag" title="Kommentieren geht, Schließen und Labels nicht">nur lesen</span>'}
            ${r.error ? `<span class="tag bad" title="${esc(r.error)}">Fehler</span>` : ""}
            <small>${r.selected ? r.open + " offen" : ""}${r.manual ? ` <button class="mini danger" data-rdel="${r.id}" title="entfernen">✕</button>` : ""}</small></label>`).join("")
          : '<p class="muted" style="padding:10px">Keine Repos gefunden.</p>'}</div>
        <div class="row" style="margin-top:8px"><button class="primary" id="gSel">Auswahl speichern</button></div>
        <div class="row" style="margin-top:12px">
          <label style="flex:1;min-width:220px">Anderes Repo hinzufügen (besitzer/name oder Link) <input id="gAdd" placeholder="z. B. rinkelzz/zeiterfassung"></label>
          <label>&nbsp;<button id="gAddBtn">Hinzufügen</button></label></div>
        <p class="muted small">Auch Repos, die dir nicht gehören: Issues sehen und kommentieren geht wie auf GitHub selbst, Schließen und Labels nur mit Schreibrechten.
          Abgleich alle paar Minuten automatisch.</p>` : ""}
      <div class="err" id="qgErr"></div>
    </section>
    </div>`;

  // ntfy
  if ($("tNew")) $("tNew").onclick = () => { ck.editTopic = "new"; renderQuellen(); };
  if (ck.editTopic === "new") bindTopicForm(null);
  else if (ck.editTopic) bindTopicForm(t.find(x => x.id === ck.editTopic));
  $$("#quellenMain [data-tedit]").forEach(b => b.onclick = () => { ck.editTopic = Number(b.dataset.tedit); renderQuellen(); });
  $$("#quellenMain [data-ttest]").forEach(b => b.onclick = async () => {
    $("qnErr").textContent = ""; b.disabled = true;
    try { const r = await api(`ntfy/topics/${b.dataset.ttest}/test`, { method: "POST" }); okMsg($("qnErr"), r.message); }
    catch (e) { $("qnErr").textContent = e.message; } finally { b.disabled = false; }
  });
  $$("#quellenMain [data-tpoll]").forEach(b => b.onclick = async () => {
    $("qnErr").textContent = ""; b.disabled = true;
    try { const r = await api(`ntfy/topics/${b.dataset.tpoll}/poll`, { method: "POST" }); await showQuellen(); okMsg($("qnErr"), `${r.new} neue Nachricht(en).`); refreshOverview(); }
    catch (e) { $("qnErr").textContent = e.message; b.disabled = false; }
  });
  $$("#quellenMain [data-tpause]").forEach(b => b.onclick = async () => {
    const x = t.find(y => y.id === Number(b.dataset.tpause));
    await api("ntfy/topics/" + x.id, { method: "PATCH", body: { active: !x.active } }); showQuellen();
  });
  $$("#quellenMain [data-tdel]").forEach(b => b.onclick = async () => {
    const x = t.find(y => y.id === Number(b.dataset.tdel));
    if (!confirm(`Topic „${x.name}“ entfernen?\n\nDie ${x.total} gespeicherten Nachrichten im Cockpit werden mit gelöscht. Auf dem Handy ändert sich nichts.`)) return;
    await api("ntfy/topics/" + x.id, { method: "DELETE" }); showQuellen(); refreshOverview();
  });

  // GitHub
  const gErr = (e) => { $("qgErr").textContent = e.message; };
  $("gSave").onclick = async () => {
    $("qgErr").textContent = "";
    const tok = $("gToken").value.trim(); if (!tok) { okMsg($("qgErr"), "Unverändert."); return; }
    $("gSave").disabled = true; $("gSave").textContent = "Prüfe …";
    try { ck.account = await api("github/token", { method: "PUT", body: { token: tok } }); renderQuellen(); okMsg($("qgErr"), "Token gespeichert – jetzt die Repos anhaken."); }
    catch (e) { gErr(e); $("gSave").disabled = false; $("gSave").textContent = "Speichern"; }
  };
  if ($("gDel")) $("gDel").onclick = async () => {
    if (!confirm("GitHub-Token entfernen? Die Issue-Liste bleibt, wird aber nicht mehr abgeglichen.")) return;
    ck.account = await api("github/token", { method: "PUT", body: { token: "" } }); renderQuellen();
  };
  if ($("gRefresh")) $("gRefresh").onclick = async () => {
    try { await api("github/repos/refresh", { method: "POST" }); ck.account = await api("github/account"); renderQuellen(); } catch (e) { gErr(e); }
  };
  if ($("gSel")) $("gSel").onclick = async () => {
    $("qgErr").textContent = "";
    try {
      await api("github/repos/selection", { method: "PUT", body: { selected: $$("#quellenMain [data-rsel]").filter(c => c.checked).map(c => Number(c.dataset.rsel)) } });
      $("gSel").disabled = true; $("gSel").textContent = "Gleiche ab …";
      const r = await api("github/sync", { method: "POST" });
      ck.account = await api("github/account"); renderQuellen(); refreshOverview();
      if (r.errors.length) $("qgErr").textContent = r.errors.join(" · "); else okMsg($("qgErr"), `Gespeichert – ${r.repos} Repo(s) abgeglichen.`);
    } catch (e) { gErr(e); }
  };
  if ($("gAddBtn")) $("gAddBtn").onclick = async () => {
    $("qgErr").textContent = "";
    try { await api("github/repos", { method: "POST", body: { full_name: $("gAdd").value.trim() } }); ck.account = await api("github/account"); renderQuellen(); refreshOverview(); okMsg($("qgErr"), "Hinzugefügt."); }
    catch (e) { gErr(e); }
  };
  $$("#quellenMain [data-rdel]").forEach(b => b.onclick = async (e) => {
    e.preventDefault();
    try { await api("github/repos/" + b.dataset.rdel, { method: "DELETE" }); ck.account = await api("github/account"); renderQuellen(); refreshOverview(); }
    catch (err) { gErr(err); }
  });
}
