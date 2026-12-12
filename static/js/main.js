"use strict";
/* Own_LocalDB workbench - start-up, login, schema loading, command palette, tool rail, wiring. */
const HOME = "home:main";

/* ---- login ---- */
async function doLogin(e) {
  if (e) e.preventDefault(); $("loginMsg").textContent = "";
  try {
    const d = await api("/login", {method: "POST", body: {username: $("user").value.trim(), password: $("pass").value}});
    S.token = d.token; try { sessionStorage.setItem("xdb_token", S.token); } catch (x) {}
    S.user = d.username; S.role = d.role; start();
  } catch (err) { $("loginMsg").className = "msg"; $("loginMsg").textContent = err.message; }
}
async function doRegister() {
  try { const d = await api("/register", {method: "POST", body: {username: $("user").value.trim(), password: $("pass").value}}); $("loginMsg").className = "msg ok"; $("loginMsg").textContent = d.message + " Now log in."; }
  catch (err) { $("loginMsg").className = "msg"; $("loginMsg").textContent = err.message; }
}
function logout() {
  S.token = ""; S.db = null; S.schema = null; try { sessionStorage.removeItem("xdb_token"); } catch (e) {}
  closeAllTabs(HOME); $("app").classList.add("hidden"); $("login").classList.remove("hidden"); $("pass").value = "";
}

/* ---- start ---- */
let started = false;
async function start() {
  $("login").classList.add("hidden"); $("app").classList.remove("hidden");
  if (!S.user) { try { const m = await api("/me"); S.user = m.username; S.role = m.role; } catch (e) { return; } }
  $("who").textContent = S.user; $("stUser").textContent = S.user + " (" + S.role + ")";
  if (!started) {
    started = true; buildRail(); initAi();
    if (innerWidth < 980) $("body").classList.add("nav-off");
    if (innerWidth >= 980 && (store("xdb_ai_open") === "1" || (store("xdb_ai_open") === null && innerWidth >= 1280))) $("body").classList.add("ai-open");
    openTab("home", "main", "Overview", "home", buildHome, {closable: false});
  }
  applyTheme(); await consoleCall("", true); await refreshDbs(); refreshHome();
  const last = store("xdb_last_db_" + S.mode); if (last && S.dbs.some(d => d.name === last)) await openDb(last);
}
async function loadSchema() {
  if (!S.db) { S.schema = null; renderNav(); refreshHome(); return; }
  try { S.schema = await api(dbUrl() + "/diagram"); } catch (err) { toast(err.message, true); return; }
  renderNav(); S.tabs.forEach(t => { if (t.onSchema) t.onSchema(t); }); refreshHome(); drawSugg();
}
async function openDb(name) {
  const r = await consoleCall("use " + name, true);
  if (!(r && r.database === name)) { toast("Could not open " + name + (r && r.output ? ": " + r.output : "."), true); return; }
  S.db = name; S.schema = null; S.openTables.clear(); closeAllTabs(HOME); setDbLabels(); store("xdb_last_db_" + S.mode, name);
  AI.chatId = null; clear($("chatLog")); await refreshDbs(); await loadSchema(); activateTab(HOME);
}
function needDb(fn) { return (...a) => { if (!S.db) { toast("Open a database in the navigator first.", true); return; } return fn(...a); }; }

/* ---- left rail ---- */
function buildRail() {
  const items = [
    ["home", "Overview", () => activateTab(HOME)], ["diagram", "ER diagram", needDb(() => openDiagram())], ["query", "Query editor", needDb(() => openQuery(""))],
    ["design", "Design a table", needDb(() => openDesigner())], ["export", "Export SQL", needDb(() => openExport())], "-",
    ["import", "Smart import (AI)", needDb(() => openImport()), "ai"], ["column", "AI column", needDb(() => openAiColumn()), "ai"], ["app", "App Builder (AI)", () => openBuilder(), "ai"], "spacer",
    ["lock", "Project keys", () => openKeys()], ["book", "API docs", () => window.open("/docs", "_blank", "noopener")]];
  const rail = $("rail");
  items.forEach(it => {
    if (it === "-") { rail.appendChild(h("hr")); return; }
    if (it === "spacer") { rail.appendChild(h("span", {style: "flex:1"})); return; }
    rail.appendChild(h("button", {class: it[3] || "", "aria-label": it[1], onclick: it[2]}, ic(it[0]), h("span", {class: "tip", text: it[1]})));
  });
}

/* ---- command palette ---- */
function openPalette() {
  const items = [];
  const act = (label, icon, run, g) => items.push({label, icon, run, g: g || "action"});
  tablesOf().forEach(t => act("Open table " + t.name, "table", () => openTable(t.name), "table"));
  S.dbs.forEach(d => act("Open database " + d.name, "db", () => openDb(d.name), "database"));
  act("Overview", "home", () => activateTab(HOME)); act("New database", "db", newDb);
  if (S.db) {
    act("ER diagram", "diagram", () => openDiagram()); act("New query", "query", () => openQuery("")); act("Design a table", "design", () => openDesigner());
    act("Export SQL (PostgreSQL, MySQL, SQLite)", "export", () => openExport()); act("Smart import", "import", () => openImport(), "AI"); act("AI column", "column", () => openAiColumn(), "AI");
    act("Ask the AI about this database", "chat", () => aiShow("chat"), "AI"); act("Let the AI do something (design, check, fix)", "spark", () => aiShow("do"), "AI");
  }
  act("App Builder", "app", () => openBuilder(), "AI"); act("Project keys", "lock", () => openKeys()); act("Show or hide output", "term", () => showOutput());
  act("Switch light or dark theme", "sun", () => { applyTheme(isLight() ? "dark" : "light"); }); act("Log out", "logout", logout);
  const inp = h("input", {placeholder: "Type a table, database or action…", "aria-label": "Command palette", autocomplete: "off", spellcheck: "false"}), list = h("div", {id: "palList", role: "listbox"});
  let shown = [], at = 0;
  const root = h("div", {class: "scrim", id: "palette"}, h("div", {class: "dlg", role: "dialog", "aria-modal": "true", "aria-label": "Command palette"}, inp, list));
  const close = () => root.remove();
  const paint = () => {
    const q = inp.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    shown = items.filter(i => q.every(w => i.label.toLowerCase().includes(w))).slice(0, 40); at = Math.min(at, Math.max(0, shown.length - 1)); clear(list);
    if (!shown.length) list.appendChild(h("div", {class: "pi mute", text: "Nothing matches."}));
    shown.forEach((i, n) => list.appendChild(h("div", {class: "pi" + (n === at ? " on" : ""), role: "option", onclick: () => { close(); i.run(); }}, ic(i.icon, "sm"), i.label, h("span", {class: "g", text: i.g}))));
    const on = list.querySelector(".on"); if (on) on.scrollIntoView({block: "nearest"});
  };
  inp.addEventListener("input", () => { at = 0; paint(); });
  root.addEventListener("keydown", e => {
    if (e.key === "Escape") close(); else if (e.key === "ArrowDown") { at = Math.min(shown.length - 1, at + 1); paint(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { at = Math.max(0, at - 1); paint(); e.preventDefault(); } else if (e.key === "Enter" && shown[at]) { close(); shown[at].run(); }
  });
  root.addEventListener("mousedown", e => { if (e.target === root) close(); });
  $("overlay").appendChild(root); paint(); inp.focus();
}

/* ---- wiring ---- */
$("loginForm").addEventListener("submit", doLogin);
$("regBtn").onclick = doRegister;
$("palBtn").onclick = openPalette;
$("aiToggle").onclick = () => aiToggle();
$("themeBtn").onclick = () => applyTheme(isLight() ? "dark" : "light");
$("navToggle").onclick = () => { $("body").classList.toggle("nav-off"); if (innerWidth < 980 && !$("body").classList.contains("nav-off")) $("body").classList.remove("ai-open"); };
$("newDbBtn").onclick = newDb;
$("navRefresh").onclick = async () => { await refreshDbs(); await loadSchema(); };
$("navFilter").oninput = e => { S.filter = e.target.value; renderNav(); };
$("userBtn").onclick = e => { const r = e.currentTarget.getBoundingClientRect();
  menu(Math.max(8, r.right - 200), r.bottom + 4, [{label: S.user + " (" + S.role + ")", icon: "user", run: () => {}}, "-", {label: "Project keys", icon: "lock", run: openKeys},
    {label: "API docs", icon: "book", run: () => window.open("/docs", "_blank", "noopener")}, "-", {label: "Log out", icon: "logout", run: logout}]); };
$("run").onclick = () => runCmd();
$("yes").onclick = () => runCmd("yes"); $("no").onclick = () => runCmd("no");
$("cmd").addEventListener("keydown", e => {
  if (e.key === "Enter") runCmd();
  else if (e.key === "ArrowUp" && cmdPos > 0) { cmdPos--; $("cmd").value = cmdHist[cmdPos]; e.preventDefault(); }
  else if (e.key === "ArrowDown" && cmdPos < cmdHist.length) { cmdPos++; $("cmd").value = cmdHist[cmdPos] || ""; e.preventDefault(); }
});
$("outClear").onclick = () => clear($("outLog")); $("outClose").onclick = () => showOutput(false);
$("stOut").onclick = () => showOutput();
$("stAi").onclick = async () => { showOutput(true); await consoleCall("ai status"); };
$("modeSeg").addEventListener("click", async e => {
  const m = e.target.dataset && e.target.dataset.m; if (!m || m === S.mode) return;
  S.mode = m; S.db = null; S.schema = null; S.openTables.clear(); [...$("modeSeg").children].forEach(b => b.classList.toggle("on", b.dataset.m === m));
  closeAllTabs(HOME); setDbLabels(); await consoleCall("", true); await refreshDbs(); renderNav(); refreshHome(); activateTab(HOME);
  toast("Switched to " + (m === "sql" ? "SQL" : "NoSQL") + " mode.");
});
addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (!$("app").classList.contains("hidden") && !$("palette")) openPalette(); }
});
applyTheme();
if (S.token) start();
