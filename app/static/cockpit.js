"use strict";
// Cockpit: Übersicht, ntfy-Nachrichten, GitHub-Issues, Verbindungen (pro Benutzer).
// Nutzt Hilfen aus app.js: $, $$, api, esc, state, okMsg, showTab.

const ck = {
  ov: null,
  msgs: [], mf: { topic: "", unread: false, prio: 1, q: "" }, msgMore: false,
  issues: [], labels: [], f: { state: "open", kind: "all", repo: "", label: "", q: "" }, sel: null, detail: null,
  snippets: null, actions: null, acTimer: null, editSnippet: null, notif: null, bridge: null, revealed: {},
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
  const n = ck.ov.ntfy.unread, g = ck.ov.github.unseen, f = ck.ov.github.failing.length;
  $("ntfyBadge").textContent = n; $("ntfyBadge").classList.toggle("hidden", !n);
  $("ghBadge").textContent = g; $("ghBadge").classList.toggle("hidden", !g);
  $("acBadge").textContent = f; $("acBadge").classList.toggle("hidden", !f);
  notifyChanges(ck.ov);
}
window.cockpitStart = function () {
  refreshOverview();
  clearInterval(ck.timer);
  ck.timer = setInterval(async () => {
    if (document.hidden || !state.me) return;
    const sig = () => ck.ov ? [ck.ov.ntfy.latest.map(m => m.id).join(), ck.ov.github.unseen, ck.ov.ntfy.unread,
      ck.ov.github.failing.map(r => r.run_id).join(), ck.ov.github.running].join("|") : "";
    const before = sig();
    await refreshOverview();
    const after = sig();
    if (before === after || typing()) return;
    if (state.tab === "start") renderStart();
    if (state.tab === "ntfy") loadMessages().catch(() => {});
    if (state.tab === "actions") showActions().catch(() => {});
  }, POLL_MS);
};
window.docShow = async function (name) {
  if (name === "start") { await refreshOverview(); renderStart(); }
  if (name === "ntfy") await showNtfy();
  if (name === "issues") await showIssues();
  if (name === "actions") await showActions();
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
      <div class="card kpi" data-go="issues"><b>${g.open}</b><span>offene Issues${g.open_prs ? ` · ${g.open_prs} PRs` : ""}</span></div>
      <div class="card kpi" data-go="issues"><b>${g.new_24h}</b><span>neue Issues seit gestern</span></div>
      <div class="card kpi ${g.failing.length ? "failbox" : ""}" data-go="actions"><b>${g.failing.length ? "✗ " + g.failing.length : g.running ? "⏳ " + g.running : "✓"}</b>
        <span>${g.failing.length ? "fehlgeschlagene Workflows" : g.running ? "Läufe gerade aktiv" : "Actions alle grün"}</span></div>
    </div>
    ${g.failing.length ? `<section class="card failbox"><div class="ctitle"><h2>🚦 Fehlgeschlagen</h2><a href="#actions" data-go="actions">alle Actions →</a></div>
      ${g.failing.map(r => `<div class="msg"><div class="prio p5"></div><div class="body"><div class="t">${esc(r.name)} #${r.run_number}</div>
        <div class="m">${esc(r.repo)} · ${esc(r.branch)} · ${ago(r.updated_at)}</div></div>
        <div class="meta"><a href="${esc(safeUrl(r.html_url))}" target="_blank" rel="noopener noreferrer">Log ↗</a></div></div>`).join("")}</section>` : ""}
    <div class="two">
      <section class="card"><div class="ctitle"><h2>Neueste ntfy-Nachrichten</h2><a href="#ntfy" data-go="ntfy">alle →</a></div>
        ${n.latest.length ? n.latest.map(m => msgHtml(m, false)).join("") :
          `<p class="muted">${n.topics.length ? "Noch keine Nachrichten empfangen." : "Noch kein Topic eingerichtet."}</p>`}</section>
      <section class="card"><div class="ctitle"><h2>Offene Issues pro Repo</h2><a href="#issues" data-go="issues">alle →</a></div>
        ${g.repos.length ? `<table><thead><tr><th>Repo</th><th class="num">offen</th><th class="num">PRs</th><th class="num">neu</th><th>zuletzt</th></tr></thead><tbody>` +
          g.repos.map(r => `<tr data-repo="${r.id}" style="cursor:pointer"><td>${esc(r.full_name.split("/")[1] || r.full_name)}
              ${r.error ? ' <span class="tag bad" title="' + esc(r.error) + '">Fehler</span>' : ""}</td>
            <td class="num">${r.open}</td><td class="num">${r.prs || "–"}</td><td class="num">${r.unseen ? `<span class="nbadge">${r.unseen}</span>` : "–"}</td>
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
      <select id="iKind"><option value="all">Issues &amp; PRs</option><option value="issue">nur Issues</option><option value="pr">nur Pull Requests</option></select>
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
  $("iRepo").value = f.repo; $("iState").value = f.state; $("iKind").value = f.kind;
  $("iKind").onchange = () => { f.kind = $("iKind").value; loadIssues(); };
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
  const f = ck.f, p = new URLSearchParams({ state: f.state, kind: f.kind });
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
      <span><span class="ti">${prTag(i)}${esc(i.title)}</span><br><span class="rp">${esc(i.repo.split("/")[1] || i.repo)}</span>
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
    <div><h3>${prTag(d)}#${d.number} ${esc(d.title)}</h3>
      <div class="muted small">${esc(d.repo)} · geöffnet von ${esc(d.author)} · ${ago(d.created_at)} ·
        <a href="${esc(safeUrl(d.html_url))}" target="_blank" rel="noopener noreferrer">auf GitHub ↗</a></div></div>
    <div class="row"><span class="state ${d.state}">${open ? "offen" : "geschlossen"}</span>${d.labels.map(labelChip).join("")}
      ${d.can_push ? '<button class="mini" id="dLab">Labels bearbeiten</button>' : ""}</div>
    <div id="dLabBox"></div>
    ${d.body ? `<div class="cmt"><div class="h">${esc(d.author)} · ${ago(d.created_at)}</div><div class="b">${esc(d.body)}</div></div>` : ""}
    ${d.comment_list.map(c => `<div class="cmt"><div class="h">${esc(c.author)} · ${ago(c.created_at)}</div><div class="b">${esc(c.body)}</div></div>`).join("")}
    ${d.comments_error ? `<p class="err small">Kommentare: ${esc(d.comments_error)}</p>` : ""}
    <div class="row"><select id="dSnip" title="Textbaustein einfügen"><option value="">✎ Textbaustein …</option></select>
      <a href="#quellen" class="small" id="dSnipEdit">bearbeiten</a></div>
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
  fillSnippetSelect(d);
  $("dSnipEdit").onclick = (e) => { e.preventDefault(); showTab("quellen"); };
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
  [ck.topics, ck.account, ck.snippets, ck.bridge] = await Promise.all([api("ntfy/topics"), api("github/account"),
    api("github/snippets"), api("github/bridge")]);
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
          <div><b>${esc(x.name)}</b> ${x.send_only ? '<span class="tag ext" title="Wird nicht abonniert – das Cockpit schickt nur hin">📤 nur senden</span>' : x.active ? "" : '<span class="tag off">pausiert</span>'}
            <div class="muted small">${esc(x.server.replace(/^https?:\/\//, ""))}/${esc(x.topic_masked || "–")} · ${x.total} Nachrichten
              ${x.auth !== "none" ? " · 🔑 " + (x.auth === "token" ? "Token" : esc(x.auth_user)) : ""}</div>
            <div class="small">${x.send_only ? '<span class="muted">für GitHub-Meldungen aufs Handy</span>' : x.status === "verbunden" ? '<span class="ok">✓ verbunden</span>' : x.status ? `<span class="err">${esc(x.status)}</span>` : '<span class="muted">verbindet …</span>'}</div>
            ${x.public_server && x.guessable ? '<div class="small"><span class="tag warn">Hinweis</span> Kurzer oder leicht zu erratender Name auf einem öffentlichen Server – wer ihn errät, kann mitlesen und dir Nachrichten schicken. Besser einen langen, zufälligen Namen wählen.</div>' : ""}
          </div>
          <div class="row"><button class="mini" data-ttest="${x.id}" title="Testnachricht senden">Test</button>
            ${x.send_only ? "" : `<button class="mini" data-tpoll="${x.id}" title="Jetzt abholen, was der Server noch hat">Abrufen</button>`}
            <button class="mini" data-tedit="${x.id}">Bearbeiten</button>
            ${x.send_only ? "" : `<button class="mini" data-tpause="${x.id}">${x.active ? "Pausieren" : "Fortsetzen"}</button>`}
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
          <li>Unter <b>Permissions → Repositories → Add permissions</b>: <b>Issues</b>, <b>Pull requests</b> und <b>Actions</b> hinzufügen,
            jeweils auf „Read and write“ (Metadata „Read“ setzt GitHub selbst). Ohne Actions fehlt nur der Reiter 🚦 Actions.</li>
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
    </div>
    ${a.token_set ? '<section class="card" id="bridgeCard"></section>' : ""}
    <div class="two">
    <section class="card" id="snipCard"></section>
    <section class="card" id="notifCard"></section>
    </div>`;
  renderSnippets(); renderNotifCard(); renderBridge();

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


// ---------- Pull Requests ----------
function prTag(i) {
  if (!i.is_pr) return "";
  return i.draft ? '<span class="pr draft" title="Pull Request (Entwurf)">⑂ Entwurf</span>' : '<span class="pr" title="Pull Request">⑂ PR</span>';
}

// ---------- Textbausteine ----------
const SNIP_VARS = "{autor} {nummer} {titel} {repo} {ich}";
function applySnippet(text, d) {
  const me = (state.me && state.me.display_name) || "";
  return text.replace(/\{(autor|nummer|titel|repo|ich)\}/g, (_, k) =>
    ({ autor: "@" + d.author, nummer: d.number, titel: d.title, repo: d.repo, ich: me })[k]);
}
async function fillSnippetSelect(d) {
  if (!ck.snippets) { try { ck.snippets = await api("github/snippets"); } catch (e) { ck.snippets = []; } }
  const sel = $("dSnip"); if (!sel) return;
  sel.innerHTML = '<option value="">✎ Textbaustein …</option>' + ck.snippets.map(x => `<option value="${x.id}">${esc(x.title)}</option>`).join("");
  sel.classList.toggle("hidden", !ck.snippets.length);
  $("dSnipEdit").textContent = ck.snippets.length ? "bearbeiten" : "＋ Textbausteine anlegen";
  sel.onchange = () => {
    const sn = ck.snippets.find(x => x.id === Number(sel.value)); sel.value = "";
    if (!sn) return;
    const ta = $("dBody"), txt = applySnippet(sn.body, d);
    const a = ta.selectionStart || 0, b = ta.selectionEnd || 0;
    ta.value = ta.value.slice(0, a) + txt + ta.value.slice(b);
    ta.focus(); ta.selectionStart = ta.selectionEnd = a + txt.length;
  };
}
function renderSnippets() {
  const box = $("snipCard"); if (!box) return;
  const list = ck.snippets || [], ed = ck.editSnippet;
  const form = (x) => `<div class="hint snipform"><div class="fgrid"><label>Titel <input id="snTitle" maxlength="80" value="${esc(x ? x.title : "")}" placeholder="z. B. Danke + Version"></label></div>
      <label style="margin-top:8px">Text <textarea id="snBody" placeholder="Danke {autor}! Ist in der nächsten Version drin.">${esc(x ? x.body : "")}</textarea></label>
      <p class="muted small" style="margin:4px 0">Platzhalter: <code>${SNIP_VARS}</code></p>
      <div class="row"><button class="primary mini" id="snSave">Speichern</button><button class="mini" id="snCancel">Abbrechen</button></div></div>`;
  box.innerHTML = `<div class="ctitle"><h2>✎ Textbausteine</h2>${ed === "new" ? "" : '<button class="mini primary" id="snNew">＋ Baustein</button>'}</div>
    <p class="muted small" style="margin-top:0">Für Antworten auf Issues und PRs – im Issue über „✎ Textbaustein …“ einfügen.</p>
    ${ed === "new" ? form(null) : ""}
    ${list.map(x => ed === x.id ? form(x) : `<div class="snip"><div><b>${esc(x.title)}</b><pre>${esc(x.body)}</pre></div>
      <div class="row"><button class="mini" data-snedit="${x.id}">Bearbeiten</button><button class="mini danger" data-sndel="${x.id}">🗑</button></div></div>`).join("")
      || (ed === "new" ? "" : '<p class="muted">Noch keine Textbausteine.</p>')}
    <div class="err" id="snErr"></div>`;
  if ($("snNew")) $("snNew").onclick = () => { ck.editSnippet = "new"; renderSnippets(); $("snTitle").focus(); };
  if ($("snCancel")) $("snCancel").onclick = () => { ck.editSnippet = null; renderSnippets(); };
  if ($("snSave")) $("snSave").onclick = async () => {
    const body = { title: $("snTitle").value.trim(), body: $("snBody").value };
    try {
      if (ed === "new") await api("github/snippets", { method: "POST", body });
      else await api("github/snippets/" + ed, { method: "PUT", body });
      ck.snippets = await api("github/snippets"); ck.editSnippet = null; renderSnippets(); okMsg($("snErr"), "Gespeichert.");
    } catch (e) { $("snErr").textContent = e.message; }
  };
  $$("#snipCard [data-snedit]").forEach(b => b.onclick = () => { ck.editSnippet = Number(b.dataset.snedit); renderSnippets(); });
  $$("#snipCard [data-sndel]").forEach(b => b.onclick = async () => {
    const x = list.find(y => y.id === Number(b.dataset.sndel));
    if (!confirm(`Textbaustein „${x.title}“ löschen?`)) return;
    await api("github/snippets/" + x.id, { method: "DELETE" }); ck.snippets = await api("github/snippets"); renderSnippets();
  });
}

// ---------- Actions ----------
function runBadge(r) {
  if (!r) return '<span class="run off">noch nie gelaufen</span>';
  if (r.status !== "completed") return `<span class="run busy">${r.status === "queued" ? "wartet" : "läuft"}</span>`;
  const map = { success: ["ok", "✓ erfolgreich"], failure: ["bad", "✗ fehlgeschlagen"], timed_out: ["bad", "✗ Zeitüberschreitung"],
                startup_failure: ["bad", "✗ Startfehler"], cancelled: ["off", "abgebrochen"], skipped: ["off", "übersprungen"],
                neutral: ["off", "neutral"], action_required: ["busy", "wartet auf Freigabe"] };
  const [cls, txt] = map[r.conclusion] || ["off", r.conclusion || r.status];
  return `<span class="run ${cls}">${txt}</span>`;
}
async function showActions() {
  ck.actions = await api("github/actions");
  renderActions();
}
function renderActions() {
  const a = ck.actions; if (!a) return;
  const running = a.repos.some(r => r.runs.some(x => x.status !== "completed"));
  // Rote und laufende Repos nach oben
  const rank = (r) => a.failing.some(f => f.repo_id === r.id) ? 0 : r.runs.some(x => x.status !== "completed") ? 1 : 2;
  a.repos.sort((x, y) => rank(x) - rank(y) || x.full_name.localeCompare(y.full_name));
  $("actionsMain").innerHTML = `
    <div class="ptitle"><h2>GitHub Actions</h2>
      ${a.failing.length ? `<span class="run bad">${a.failing.length} fehlgeschlagen</span>` : a.repos.length ? '<span class="run ok">alles grün</span>' : ""}
      ${running ? '<span class="run busy">läuft gerade</span>' : ""}</div>
    ${!a.repos.length ? '<section class="card"><p>Noch keine Repos ausgewählt.</p><button class="primary" data-go="quellen">🔌 Repos auswählen</button></section>' : ""}
    ${a.repos.map(r => `<section class="card">
      <div class="ctitle"><h2>${esc(r.full_name)}</h2><button class="mini" data-acref="${r.id}" title="Läufe jetzt neu laden">↻ neu laden</button></div>
      ${r.actions_error ? `<p class="err small">${esc(r.actions_error)}</p>` : ""}
      ${r.workflows.length ? `<div class="scroll"><table><thead><tr><th>Workflow</th><th>letzter Lauf</th><th>wann</th><th>Branch</th><th></th></tr></thead><tbody>` +
        r.workflows.map(w => `<tr class="wfrow"><td><b>${esc(w.name)}</b><br><span class="muted small mono">${esc(w.path.replace(".github/workflows/", ""))}</span></td>
          <td>${w.last_run ? `<a href="${esc(safeUrl(w.last_run.html_url))}" target="_blank" rel="noopener noreferrer">${runBadge(w.last_run)}</a> <span class="muted small">#${w.last_run.run_number}</span>` : runBadge(null)}</td>
          <td class="nowrap">${w.last_run ? ago(w.last_run.created_at) : "–"}</td><td>${w.last_run ? esc(w.last_run.branch) : "–"}</td>
          <td class="num">${r.can_push && w.state === "active" ? `<button class="mini primary" data-dispatch="${r.id}:${w.workflow_id}" data-wfname="${esc(w.name)}" data-branch="${esc(r.default_branch || "main")}">▶ Starten</button>` : ""}</td></tr>`).join("") +
        "</tbody></table></div>" : (r.actions_error ? "" : '<p class="muted">Keine Workflows in diesem Repo.</p>')}
      ${r.runs.length ? `<details class="small" style="margin-top:8px"><summary>Letzte Läufe (${r.runs.length})</summary>
        <table style="margin-top:6px"><tbody>${r.runs.map(x => `<tr><td>${runBadge(x)}</td><td>${esc(x.name)} #${x.run_number}</td>
          <td>${esc(x.branch)}</td><td class="muted">${esc(x.event)}</td><td class="nowrap">${ago(x.created_at)}</td>
          <td><a href="${esc(safeUrl(x.html_url))}" target="_blank" rel="noopener noreferrer">↗</a></td></tr>`).join("")}</tbody></table></details>` : ""}
    </section>`).join("")}
    <p class="muted small">„▶ Starten“ entspricht „Run workflow“ auf GitHub (auf dem Standard-Branch) und klappt nur bei Workflows mit
      <code>on: workflow_dispatch</code>. Dafür braucht der Token das Recht „Actions: Read and write“.</p>
    <div class="err" id="acErr"></div>`;
  $$("#actionsMain [data-go]").forEach(el => el.onclick = () => showTab(el.dataset.go));
  $$("#actionsMain [data-acref]").forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { ck.actions = await api(`github/actions/${b.dataset.acref}/refresh`, { method: "POST" }); renderActions(); refreshOverview(); }
    catch (e) { $("acErr").textContent = e.message; b.disabled = false; }
  });
  $$("#actionsMain [data-dispatch]").forEach(b => b.onclick = async () => {
    const [rid, wid] = b.dataset.dispatch.split(":");
    if (!confirm(`„${b.dataset.wfname}“ auf ${b.dataset.branch} starten?`)) return;
    $("acErr").textContent = ""; b.disabled = true;
    try {
      const r = await api(`github/actions/${rid}/workflows/${wid}/dispatch`, { method: "POST", body: {} });
      okMsg($("acErr"), r.message);
      setTimeout(async () => { try { ck.actions = await api(`github/actions/${rid}/refresh`, { method: "POST" }); if (state.tab === "actions") renderActions(); } catch (e) { /* egal */ } }, 5000);
    } catch (e) { $("acErr").textContent = e.message; b.disabled = false; }
  });
  // Solange etwas läuft: alle 10 Sekunden nachsehen
  clearTimeout(ck.acTimer);
  if (running) ck.acTimer = setTimeout(async () => {
    if (state.tab !== "actions" || typing()) return;
    for (const r of ck.actions.repos.filter(x => x.runs.some(y => y.status !== "completed"))) {
      try { ck.actions = await api(`github/actions/${r.id}/refresh`, { method: "POST" }); } catch (e) { /* egal */ }
    }
    renderActions(); refreshOverview();
  }, 10000);
}

// ---------- Suche in der Kopfzeile ----------
(function () {
  const inp = $("gq"), box = $("gres"); if (!inp) return;
  let tmr, seq = 0;
  const close = () => box.classList.add("hidden");
  inp.addEventListener("input", () => {
    clearTimeout(tmr);
    const q = inp.value.trim();
    if (q.length < 2) { close(); return; }
    tmr = setTimeout(async () => {
      const my = ++seq;
      let r; try { r = await api("search?q=" + encodeURIComponent(q)); } catch (e) { return; }
      if (my !== seq) return;
      box.innerHTML = (r.messages.length ? "<h4>ntfy-Nachrichten</h4>" + r.messages.map(m =>
          `<button data-sm="${m.id}" data-q="${esc(m.title)}">🔔 ${esc(m.title)}<small>${esc(m.topic)} · ${fmtTs(m.ts)} · ${esc(m.text)}</small></button>`).join("") : "") +
        (r.issues.length ? "<h4>Issues &amp; PRs</h4>" + r.issues.map(i =>
          `<button data-si="${i.id}">${i.is_pr ? "⑂" : "🐙"} #${i.number} ${esc(i.title)}<small>${esc(i.repo)} · ${i.state === "open" ? "offen" : "geschlossen"} · ${ago(i.updated_at)}</small></button>`).join("") : "") ||
        '<div class="none">Nichts gefunden.</div>';
      box.classList.remove("hidden");
      $$("#gres [data-sm]").forEach(b => b.onclick = () => {
        close(); inp.value = ""; Object.assign(ck.mf, { topic: "", unread: false, prio: 1, q: b.dataset.q });
        showTab("ntfy");
      });
      $$("#gres [data-si]").forEach(b => b.onclick = async () => {
        close(); inp.value = "";
        Object.assign(ck.f, { state: "all", kind: "all", repo: "", label: "", q: "" });
        ck.sel = Number(b.dataset.si); ck.detail = null;
        await showTab("issues"); openIssue(ck.sel);
      });
    }, 220);
  });
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { inp.value = ""; close(); inp.blur(); }
    if (e.key === "Enter") { const first = box.querySelector("button"); if (first) first.click(); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".hsearch")) close(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !typing() && !e.ctrlKey && !e.metaKey) { e.preventDefault(); inp.focus(); }
  });
})();

// ---------- Browser-Benachrichtigungen (pro Gerät) ----------
const NOTIF_KEY = "ckp_notify";
function notifSettings() {
  try { return Object.assign({ on: false, prio: 3, issues: true, runs: true }, JSON.parse(localStorage.getItem(NOTIF_KEY) || "{}")); }
  catch (e) { return { on: false, prio: 3, issues: true, runs: true }; }
}
function saveNotif(v) { try { localStorage.setItem(NOTIF_KEY, JSON.stringify(v)); } catch (e) { /* privat */ } }
function notifAvailable() {
  if (!("Notification" in window)) return "Dieser Browser kann keine Benachrichtigungen anzeigen.";
  if (!window.isSecureContext) return "Benachrichtigungen gibt es nur über https (DSM-Fenster über https oder Reverse Proxy) – nicht über http im LAN.";
  return "";
}
function pop(title, body, tab) {
  try {
    const n = new Notification(title, { body: body || "", icon: "static/icon.png", tag: "cockpit-" + tab + "-" + title });
    n.onclick = () => { window.focus(); showTab(tab); n.close(); };
  } catch (e) { /* manche Browser nur über Service Worker – dann eben nicht */ }
}
function notifyChanges(ov) {
  const prev = ck.notif;
  const cur = { maxMsg: Math.max(0, ...ov.ntfy.latest.map(m => m.id)), failing: ov.github.failing.map(r => r.run_id),
                unseen: ov.github.unseen };
  ck.notif = cur;
  const st = notifSettings();
  if (!prev || !st.on || notifAvailable() || Notification.permission !== "granted") return;
  ov.ntfy.latest.filter(m => m.id > prev.maxMsg && !m.read && m.priority >= st.prio).reverse()
    .forEach(m => pop(m.title || m.topic, m.title ? m.message : m.message.slice(0, 200), "ntfy"));
  if (st.runs) ov.github.failing.filter(r => !prev.failing.includes(r.run_id))
    .forEach(r => pop(`✗ ${r.name} fehlgeschlagen`, `${r.repo} · ${r.branch} · #${r.run_number}`, "actions"));
  if (st.issues && cur.unseen > prev.unseen)
    pop(`${cur.unseen - prev.unseen} neue oder geänderte Issues/PRs`, "", "issues");
}
function renderNotifCard() {
  const box = $("notifCard"); if (!box) return;
  const st = notifSettings(), why = notifAvailable();
  const perm = why ? "" : Notification.permission;
  box.innerHTML = `<h2>🔔 Benachrichtigungen auf diesem Gerät</h2>
    <p class="muted small" style="margin-top:0">Der Browser meldet sich, solange das Cockpit in einem Tab oder im DSM-Fenster offen ist.
      Die Einstellung gilt nur für dieses Gerät und diesen Browser.</p>
    ${why ? `<p class="small"><span class="tag warn">Nicht möglich</span> ${esc(why)}</p>` : `
    <label class="inline"><input type="checkbox" id="nfOn" ${st.on && perm === "granted" ? "checked" : ""}> Benachrichtigungen einschalten</label>
    ${perm === "denied" ? '<p class="small err">Der Browser hat Benachrichtigungen für diese Seite blockiert – in den Website-Einstellungen des Browsers erlauben.</p>' : ""}
    <div class="fgrid" style="margin-top:8px">
      <label>ntfy-Nachrichten ab Priorität <select id="nfPrio"><option value="1">alle</option><option value="3">normal und höher</option>
        <option value="4">hoch und dringend</option><option value="5">nur dringend</option></select></label>
    </div>
    <label class="inline" style="margin-top:8px"><input type="checkbox" id="nfIssues" ${st.issues ? "checked" : ""}> neue oder geänderte Issues/PRs</label>
    <label class="inline"><input type="checkbox" id="nfRuns" ${st.runs ? "checked" : ""}> fehlgeschlagene GitHub-Actions-Läufe</label>
    <div class="row" style="margin-top:8px"><button class="mini" id="nfTest">Test-Benachrichtigung</button></div>`}
    <div class="err" id="nfErr"></div>`;
  if (why) return;
  $("nfPrio").value = String(st.prio);
  const save = () => saveNotif({ on: $("nfOn").checked, prio: Number($("nfPrio").value), issues: $("nfIssues").checked, runs: $("nfRuns").checked });
  $("nfOn").onchange = async () => {
    if ($("nfOn").checked && Notification.permission !== "granted") {
      const p = await Notification.requestPermission();
      if (p !== "granted") { $("nfOn").checked = false; save(); renderNotifCard(); return; }
    }
    save(); okMsg($("nfErr"), $("nfOn").checked ? "Eingeschaltet." : "Ausgeschaltet.");
  };
  ["nfPrio", "nfIssues", "nfRuns"].forEach(id => { $(id).onchange = save; });
  $("nfTest").onclick = async () => {
    if (Notification.permission !== "granted" && (await Notification.requestPermission()) !== "granted") {
      $("nfErr").textContent = "Der Browser hat keine Erlaubnis gegeben."; return;
    }
    pop("Cockpit", "So sehen Benachrichtigungen aus.", "start");
  };
}


// ---------- GitHub-Meldungen aufs Handy (Brücke) ----------
function copyText(t, el) {
  try { navigator.clipboard.writeText(t); okMsg(el, "Kopiert."); } catch (e) { /* egal */ }
}
function renderBridge() {
  const box = $("bridgeCard"); if (!box || !ck.bridge) return;
  const b = ck.bridge, repos = (ck.account.repos || []).filter(r => r.selected);
  const shown = b.topic && ck.revealed[b.topic.id];
  const howto = (name, server) => `<ol class="small" style="padding-left:20px;margin:6px 0">
      <li>ntfy-App auf dem Handy öffnen → <b>＋</b> (Topic abonnieren).</li>
      <li>Topic-Name eintragen: <code>${esc(name)}</code> <button class="mini" data-copy="${esc(name)}">Kopieren</button>
        ${server.replace(/\/$/, "") !== "https://ntfy.sh" ? `<br>„Anderen Server verwenden“: <code>${esc(server)}</code>` : ""}</li>
      <li><b>Subscribe</b> – fertig. Mit „Test“ prüfen.</li></ol>`;
  box.innerHTML = `<div class="ctitle"><h2>📲 GitHub-Meldungen aufs Handy</h2>
      ${b.topic ? `<label class="inline"><input type="checkbox" id="brOn" ${b.enabled ? "checked" : ""}> eingeschaltet</label>` : ""}</div>
    <p class="muted small" style="margin-top:0">Das Cockpit schickt neue Issues, PRs, Kommentare und rote Workflows deiner Repos als ntfy-Push –
      beim Abgleich alle paar Minuten, jedes Ereignis nur einmal. Mehr als ${6} auf einmal kommen als eine Sammelmeldung.</p>
    ${!b.topic ? `<div class="hint">
        <p style="margin-top:0"><b>Am besten mit einem eigenen Topic</b> – dann kannst du die GitHub-Meldungen auf dem Handy getrennt stumm schalten.</p>
        <div class="row"><button class="primary" id="brNew">Eigenes Topic anlegen</button>
          ${b.topics.length ? `<span class="muted small">oder vorhandenes:</span>
            <select id="brPick"><option value="">– wählen –</option>${b.topics.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("")}</select>` : ""}</div>
      </div>` : `
      <div class="row"><span>Ziel: <b>${esc(b.topic.name)}</b> <span class="muted small mono">${esc(b.topic.server.replace(/^https?:\/\//, ""))}/${esc(shown || b.topic.topic_masked)}</span></span>
        ${shown ? "" : '<button class="mini" id="brReveal" title="Topic-Namen anzeigen, um ihn in der ntfy-App zu abonnieren">Name anzeigen</button>'}
        <button class="mini" id="brTest">Test</button>
        <select id="brPick" title="anderes Ziel-Topic">${b.topics.map(t => `<option value="${t.id}" ${t.id === b.topic.id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select></div>
      ${shown && b.topic.send_only ? howto(shown, b.topic.server) : ""}
      <div class="row" style="margin-top:10px">
        <label class="inline"><input type="checkbox" data-ev="ev_issues" ${b.ev_issues ? "checked" : ""}> neue Issues</label>
        <label class="inline"><input type="checkbox" data-ev="ev_prs" ${b.ev_prs ? "checked" : ""}> neue PRs</label>
        <label class="inline"><input type="checkbox" data-ev="ev_comments" ${b.ev_comments ? "checked" : ""}> neue Kommentare</label>
        <label class="inline"><input type="checkbox" data-ev="ev_runs" ${b.ev_runs ? "checked" : ""}> fehlgeschlagene Actions</label>
      </div>
      <label class="inline" style="margin-top:6px"><input type="checkbox" data-ev="include_own" ${b.include_own ? "checked" : ""}>
        auch meine eigenen Issues, PRs und Kommentare <span class="muted small">(rote Workflows kommen immer)</span></label>
      ${repos.length ? `<h3 style="margin:12px 0 6px">Repos</h3><div class="chips">${repos.map(r =>
        `<button class="chip ${r.push ? "on" : ""}" data-rpush="${r.id}" title="${r.push ? "Meldungen an – klicken zum Stummschalten" : "stumm – klicken zum Einschalten"}">${r.push ? "🔔" : "🔕"} ${esc(r.full_name.split("/")[1] || r.full_name)}</button>`).join("")}</div>` : ""}
      <p class="small" style="margin-bottom:0">${b.last_sent ? `Zuletzt gesendet ${ago(b.last_sent)} · insgesamt ${b.sent_count}` : '<span class="muted">Noch nichts gesendet – Meldungen kommen bei neuen Ereignissen.</span>'}
        ${b.pending ? ` · <span class="tag warn">${b.pending} warten auf Zustellung</span>` : ""}</p>
      ${b.last_error ? `<p class="err small">${esc(b.last_error)}</p>` : ""}`}
    <div class="err" id="brErr"></div>`;
  const put = async (body) => {
    $("brErr").textContent = "";
    try { ck.bridge = await api("github/bridge", { method: "PUT", body }); renderBridge(); }
    catch (e) { $("brErr").textContent = e.message; }
  };
  if ($("brNew")) $("brNew").onclick = async () => {
    try {
      const r = await api("github/bridge/topic", { method: "POST", body: {} });
      ck.revealed[r.topic.id] = r.new_topic; ck.bridge = r;
      ck.topics = await api("ntfy/topics"); renderQuellen();
    } catch (e) { $("brErr").textContent = e.message; }
  };
  if ($("brPick")) $("brPick").onchange = () => { if ($("brPick").value) put({ topic_id: Number($("brPick").value), enabled: true }); };
  if ($("brOn")) $("brOn").onchange = () => put({ enabled: $("brOn").checked });
  $$("#bridgeCard [data-ev]").forEach(c => c.onchange = () => put({ [c.dataset.ev]: c.checked }));
  if ($("brReveal")) $("brReveal").onclick = async () => {
    try { const r = await api(`ntfy/topics/${b.topic.id}/reveal`); ck.revealed[b.topic.id] = r.topic; renderBridge(); }
    catch (e) { $("brErr").textContent = e.message; }
  };
  if ($("brTest")) $("brTest").onclick = async () => {
    $("brErr").textContent = "";
    try { const r = await api("github/bridge/test", { method: "POST" }); okMsg($("brErr"), r.message); }
    catch (e) { $("brErr").textContent = e.message; }
  };
  $$("#bridgeCard [data-copy]").forEach(x => x.onclick = () => copyText(x.dataset.copy, $("brErr")));
  $$("#bridgeCard [data-rpush]").forEach(x => x.onclick = async () => {
    const r = repos.find(y => y.id === Number(x.dataset.rpush));
    try { ck.account.repos = await api(`github/repos/${r.id}/push`, { method: "PUT", body: { push: !r.push } }); renderBridge(); }
    catch (e) { $("brErr").textContent = e.message; }
  });
}
