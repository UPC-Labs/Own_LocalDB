"use strict";
/* Own_LocalDB workbench - core: state, helpers, API, dialogs, tabs, navigator, output panel.
   Safety rule for this whole UI: text that comes from the server or the AI is only ever put on the page with
   textContent / createTextNode (through h()). No page text is ever built from HTML strings, and nothing is evaluated. */
const $ = id => document.getElementById(id);
const S = {token: "", mode: "sql", db: null, user: "", role: "", dbs: [], schema: null, tabs: [], active: null, filter: "", openTables: new Set()};
try { S.token = sessionStorage.getItem("xdb_token") || ""; } catch (e) {}

/* ---- tiny DOM builder ---- */
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  if (attrs) for (const k in attrs) {
    const v = attrs[k]; if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k === "style") e.style.cssText = v;
    else if (k === "value" || k === "checked" || k === "selected") e[k] = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(2)) { if (kid === null || kid === undefined || kid === false) continue; e.append(kid.nodeType ? kid : document.createTextNode(String(kid))); }
  return e;
}
const clear = el => { el.textContent = ""; return el; };
const SVGNS = "http://www.w3.org/2000/svg";
function sv(tag, attrs, text) { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text !== undefined) e.textContent = text; return e; }
function ic(name, cls) { const s = sv("svg", {"class": "ic " + (cls || ""), "aria-hidden": "true"}); s.appendChild(sv("use", {href: "#i-" + name})); return s; }
function short(t, n) { t = String(t); return t.length > n ? t.slice(0, n - 1) + "…" : t; }
function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
function hue(name) { let x = 0; for (const c of String(name)) x = (x * 31 + c.charCodeAt(0)) % 360; return x; }
const tint = name => `hsl(${hue(name)} 58% 52%)`;
const enc = encodeURIComponent;
const dbUrl = () => "/api/db/" + enc(S.db);
const tblUrl = t => dbUrl() + "/tables/" + enc(t);
const cell = v => v === null || v === undefined ? "null" : (typeof v === "object" ? JSON.stringify(v) : String(v));

/* ---- API ---- */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: Object.assign({"Content-Type": "application/json"}, S.token ? {Authorization: "Bearer " + S.token} : {}),
    body: opts.body ? JSON.stringify(opts.body) : undefined
  });
  let data = null; try { data = await res.json(); } catch (e) {}
  if (res.status === 401 && S.token) { logout(); }
  if (!res.ok) throw new Error(data && data.detail ? (typeof data.detail === "string" ? data.detail : "Invalid request") : "Request failed (" + res.status + ")");
  return data;
}
const exec = command => api(dbUrl() + "/execute", {method: "POST", body: {command}});

/* ---- toasts ---- */
function toast(text, bad) {
  const t = h("div", {class: "toast" + (bad ? " bad" : ""), role: bad ? "alert" : "status", text});
  $("toasts").appendChild(t); setTimeout(() => t.remove(), bad ? 7000 : 3200);
}
async function copyText(text, what) { try { await navigator.clipboard.writeText(text); toast((what || "Text") + " copied."); } catch (e) { toast("Your browser blocked copying. Use Download instead.", true); } }
function download(name, blob) { const a = h("a", {href: URL.createObjectURL(blob), download: name}); document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); }

/* ---- dialogs ---- */
function dialog(title, body, opts = {}) {
  const prev = document.activeElement;
  const root = h("div", {class: "scrim"});
  const close = () => { root.remove(); if (opts.onclose) opts.onclose(); if (prev && prev.focus) try { prev.focus(); } catch (e) {} };
  const box = h("div", {class: "dlg" + (opts.wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": title},
    h("header", {class: opts.ai ? "ai" : ""}, opts.icon ? ic(opts.icon) : null, title, h("span", {class: "spacer"}),
      h("button", {class: "btn ghost icon sm", "aria-label": "Close", onclick: close}, ic("x", "sm"))),
    h("div", {class: "bd"}, body));
  if (opts.footer) box.appendChild(h("div", {class: "ft"}, opts.footer(close)));
  root.appendChild(box);
  root.addEventListener("mousedown", e => { if (e.target === root) close(); });
  root.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
  $("overlay").appendChild(root);
  const first = box.querySelector("input,select,textarea,.btn.primary,.btn.ai"); if (first) first.focus();
  return {close, root, box};
}
function field(label, input, hint) { return h("div", {class: "field"}, h("label", {text: label}), input, hint ? h("span", {class: "faint", text: hint}) : null); }
/* Ask the user to type a name before something is deleted for good. */
function confirmTyped(title, what, word, doIt) {
  const inp = h("input", {class: "inp", placeholder: word, autocomplete: "off"}), go = h("button", {class: "btn danger", disabled: true, text: "Delete for good"});
  const msg = h("div", {class: "msg"});
  inp.oninput = () => { go.disabled = inp.value !== word; };
  const d = dialog(title, [h("div", {text: what}), field("Type " + word + " to confirm", inp), msg], {footer: close => [h("button", {class: "btn", onclick: close, text: "Cancel"}), go]});
  go.onclick = async () => { go.disabled = true; try { await doIt(); d.close(); } catch (err) { msg.textContent = err.message; go.disabled = false; } };
}

/* ---- context menu ---- */
function menu(x, y, items) {
  closeMenu();
  const m = h("div", {class: "menu", id: "ctxMenu", role: "menu"}, items.map(it => it === "-" ? h("hr") :
    h("button", {class: it.danger ? "danger" : "", role: "menuitem", onclick: () => { closeMenu(); it.run(); }}, it.icon ? ic(it.icon, "sm") : null, it.label)));
  document.body.appendChild(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.max(4, Math.min(x, innerWidth - r.width - 6)) + "px"; m.style.top = Math.max(4, Math.min(y, innerHeight - r.height - 6)) + "px";
  const away = e => { if (!e.target.closest || !e.target.closest("#ctxMenu")) closeMenu(); };
  menu.off = () => { removeEventListener("mousedown", away, true); removeEventListener("blur", closeMenu); };
  setTimeout(() => { addEventListener("mousedown", away, true); addEventListener("blur", closeMenu); }, 0);
}
function closeMenu() { const m = $("ctxMenu"); if (m) m.remove(); if (menu.off) menu.off(); }

/* ---- theme ---- */
function applyTheme(t) {
  if (t) { document.documentElement.dataset.theme = t; store("xdb_theme", t); }
  const light = (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme:light)").matches ? "light" : "dark")) === "light";
  const b = $("themeBtn"); if (b) { clear(b).appendChild(ic(light ? "moon" : "sun")); b.title = light ? "Switch to dark" : "Switch to light"; }
}
const isLight = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme:light)").matches ? "light" : "dark")) === "light";

/* ---- output panel (the old console, kept: commands, AI yes/no) ---- */
const cmdHist = []; let cmdPos = 0;
function log(command, text, bad) {
  const e = h("div", {class: "e"}, h("span", {class: "t", text: new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"})}),
    command ? h("span", {class: "c", text: command}) : null, h("div", {class: "r" + (bad ? " bad" : ""), text}));
  const box = $("outLog"); box.appendChild(e); while (box.children.length > 200) box.firstChild.remove(); box.scrollTop = box.scrollHeight;
}
function showOutput(on) {
  const open = on === undefined ? $("out").classList.contains("hidden") : on;
  $("out").classList.toggle("hidden", !open); if (open) $("cmd").focus();
}
async function consoleCall(command, quiet) {
  try {
    const d = await api("/api/console", {method: "POST", body: {mode: S.mode, command}});
    if (command && !quiet) log(command, d.output || "(done)");
    $("confirmBox").classList.toggle("hidden", !d.waiting_for_confirmation);
    if (d.waiting_for_confirmation && $("out").classList.contains("hidden")) showOutput(true);
    return d;
  } catch (err) { log(command, err.message, true); return null; }
}
async function runCmd(text) {
  text = (text || $("cmd").value).trim(); if (!text) return;
  cmdHist.push(text); cmdPos = cmdHist.length; $("cmd").value = "";
  const d = await consoleCall(text); if (!d) return;
  if (d.database && d.database !== S.db) { S.db = d.database; setDbLabels(); }
  await refreshDbs(); if (S.db) await loadSchema();
}

/* ---- grid (read-only, used for query results and chat) ---- */
function renderGrid(columns, rows, max) {
  max = max || 500;
  const tb = h("table", {class: "dg"}), hd = h("tr", {}, h("th", {class: "rn", text: "#"}), columns.map(c => h("th", {text: c})));
  tb.appendChild(h("thead", {}, hd)); const body = h("tbody");
  rows.slice(0, max).forEach((r, i) => body.appendChild(h("tr", {}, h("td", {class: "rn", text: i + 1}), columns.map(c => {
    const v = r[c]; return h("td", {class: (v === null || v === undefined ? "null " : "") + (typeof v === "number" ? "num" : ""), title: cell(v), text: cell(v)});
  }))));
  tb.appendChild(body);
  return h("div", {class: "gridbox"}, tb, rows.length > max ? h("div", {class: "note", text: "Showing the first " + max + " rows."}) : null);
}

/* ---- tabs: every tab keeps its own panel, so a half-written query is still there when you come back ---- */
function openTab(kind, key, title, icon, build, opts = {}) {
  const id = kind + ":" + key; let tab = S.tabs.find(t => t.id === id);
  if (!tab) {
    tab = {id, kind, key, title, icon, closable: opts.closable !== false, panel: h("div", {class: "view hidden", role: "tabpanel"})};
    S.tabs.push(tab); $("views").appendChild(tab.panel); build(tab);
  }
  activateTab(id); return tab;
}
function activateTab(id) {
  S.active = id; S.tabs.forEach(t => t.panel.classList.toggle("hidden", t.id !== id));
  renderTabs(); const t = S.tabs.find(x => x.id === id); if (t && t.onShow) t.onShow(t);
}
function closeTab(id) {
  const i = S.tabs.findIndex(t => t.id === id); if (i < 0) return; const t = S.tabs[i]; if (t.onClose) t.onClose(t);
  t.panel.remove(); S.tabs.splice(i, 1);
  if (S.active === id) activateTab((S.tabs[i] || S.tabs[i - 1] || S.tabs[0]).id); else renderTabs();
}
function closeAllTabs(keep) { S.tabs.filter(t => t.id !== keep).forEach(t => { if (t.onClose) t.onClose(t); t.panel.remove(); }); S.tabs = S.tabs.filter(t => t.id === keep); }
function renderTabs() {
  const bar = clear($("tabs"));
  S.tabs.forEach(t => bar.appendChild(h("div", {class: "tab" + (t.id === S.active ? " on" : ""), role: "tab", "aria-selected": t.id === S.active ? "true" : "false", tabindex: "0", title: t.title,
    onclick: () => activateTab(t.id), onauxclick: e => { if (e.button === 1 && t.closable) closeTab(t.id); },
    onkeydown: e => { if (e.key === "Enter") activateTab(t.id); }},
    ic(t.icon, "sm"), h("span", {class: "nm", text: t.title}),
    t.closable ? h("button", {class: "x", "aria-label": "Close " + t.title, onclick: e => { e.stopPropagation(); closeTab(t.id); }}, ic("x", "sm")) : null)));
}
function tablesOf() { return S.schema ? S.schema.tables : []; }
function tableDef(name) { return tablesOf().find(t => t.name === name); }

/* ---- navigator ---- */
function setDbLabels() {
  $("dbName").textContent = S.db || "No database"; $("stDb").textContent = S.db ? (S.mode === "sql" ? "SQL" : "NoSQL") + " · " + S.db : "";
  document.title = (S.db ? S.db + " - " : "") + "Own_LocalDB";
}
async function refreshDbs() {
  try { S.dbs = await api("/api/databases?mode=" + S.mode); } catch (err) { toast(err.message, true); S.dbs = []; }
  renderNav();
}
function renderNav() {
  const tree = clear($("tree")), f = S.filter.trim().toLowerCase();
  tree.appendChild(h("div", {class: "tree-sec"}, "Databases", h("span", {class: "spacer"})));
  if (!S.dbs.length) tree.appendChild(h("div", {class: "empty", text: "No database yet. Use + above to create one."}));
  S.dbs.forEach(d => {
    const on = d.name === S.db;
    tree.appendChild(h("div", {class: "tn" + (on ? " on" : ""), role: "button", tabindex: "0", title: "Open " + d.name, onclick: () => openDb(d.name),
      onkeydown: e => { if (e.key === "Enter") openDb(d.name); },
      oncontextmenu: e => { e.preventDefault(); menu(e.clientX, e.clientY, [{label: "Open", icon: "db", run: () => openDb(d.name)}, "-", {label: "Delete database…", icon: "trash", danger: true, run: () => deleteDb(d.name)}]); }},
      ic("db", "sm"), h("span", {class: "nm", text: d.name}), h("span", {class: "cnt", text: d.type})));
  });
  if (!S.db || !S.schema) return;
  tree.appendChild(h("div", {class: "tree-sec"}, "Tables in " + S.db, h("span", {class: "spacer"}),
    h("button", {class: "btn ghost icon sm", title: "Design a new table", "aria-label": "New table", onclick: () => openDesigner()}, ic("plus", "sm"))));
  const list = tablesOf().filter(t => !f || t.name.toLowerCase().includes(f));
  if (!list.length) tree.appendChild(h("div", {class: "empty", text: tablesOf().length ? "No table matches." : "No tables yet. Design one, import a file, or ask the AI."}));
  list.forEach(t => {
    const open = S.openTables.has(t.name) || !!f, activeTab = S.active === "table:" + t.name;
    tree.appendChild(h("div", {class: "tn" + (activeTab ? " on" : "") + (open ? " open" : ""), role: "button", tabindex: "0", title: t.name,
      onclick: () => openTable(t.name), ondblclick: () => openTable(t.name),
      onkeydown: e => { if (e.key === "Enter") openTable(t.name); },
      oncontextmenu: e => { e.preventDefault(); tableMenu(e.clientX, e.clientY, t.name); }},
      h("button", {class: "x", style: "background:none;border:0;padding:0;display:grid;color:inherit", "aria-label": "Show columns of " + t.name,
        onclick: e => { e.stopPropagation(); if (S.openTables.has(t.name)) S.openTables.delete(t.name); else S.openTables.add(t.name); renderNav(); }}, ic("chev", "chev")),
      h("span", {class: "dot", style: "background:" + tint(t.name)}), h("span", {class: "nm", text: t.name}), h("span", {class: "cnt", text: t.rows})));
    if (open) {
      const rel = new Set(S.schema.relations.filter(r => r.from_table === t.name).map(r => r.from_column));
      t.columns.forEach(c => tree.appendChild(h("div", {class: "tn sub"}, c.pk ? ic("key", "sm") : h("span", {style: "width:13px"}), h("span", {class: "nm", text: c.name}),
        rel.has(c.name) ? h("span", {class: "badge fk", text: "link"}) : null, h("span", {class: "ty", text: c.type}))));
      t.indexes.forEach(i => tree.appendChild(h("div", {class: "tn sub"}, ic("search", "sm"), h("span", {class: "nm", text: "index on " + i}))));
    }
  });
}
function tableMenu(x, y, name) {
  menu(x, y, [
    {label: "Open data", icon: "table", run: () => openTable(name)},
    {label: "Structure", icon: "column", run: () => openTable(name, "structure")},
    {label: "New query on this table", icon: "query", run: () => openQuery("select * from " + name + " limit 50")},
    {label: "Show in ER diagram", icon: "diagram", run: () => openDiagram(name)},
    {label: "Copy name", icon: "copy", run: () => copyText(name, "Table name")}, "-",
    {label: "Drop table…", icon: "trash", danger: true, run: () => dropTable(name)}]);
}
function dropTable(name) {
  confirmTyped("Drop table " + name, "This deletes the table and all of its rows. It cannot be undone.", name, async () => {
    await exec("exclude " + name); closeTab("table:" + name); toast("Dropped " + name + "."); await loadSchema();
  });
}
function deleteDb(name) {
  confirmTyped("Delete database " + name, "This deletes the whole database file with every table and row. It cannot be undone.", name, async () => {
    await api("/api/databases/" + enc(name), {method: "DELETE"}); toast("Deleted " + name + ".");
    if (S.db === name) { S.db = null; S.schema = null; closeAllTabs("home:main"); setDbLabels(); activateTab("home:main"); refreshHome(); }
    await refreshDbs();
  });
}
function newDb() {
  const inp = h("input", {class: "inp", placeholder: "e.g. library", autocomplete: "off"}), msg = h("div", {class: "msg"});
  const go = async close => {
    const name = inp.value.trim(); if (!name) return;
    try {
      if (S.mode === "nosql") { const r = await consoleCall("create database " + name, true); await refreshDbs(); if (!S.dbs.some(x => x.name === name)) throw new Error((r && r.output) || "Could not create the database."); }
      else await api("/api/databases", {method: "POST", body: {name}});
      close(); await refreshDbs(); openDb(name);
    } catch (err) { msg.textContent = err.message; }
  };
  let closer = null;
  const d = dialog("New " + (S.mode === "sql" ? "SQL" : "NoSQL") + " database", [field("Name", inp, "Letters, numbers and underscores."), msg],
    {icon: "db", footer: close => { closer = close; return [h("button", {class: "btn", onclick: close, text: "Cancel"}), h("button", {class: "btn primary", onclick: () => go(close), text: "Create database"})]; }});
  inp.addEventListener("keydown", e => { if (e.key === "Enter") go(d.close); });
}
