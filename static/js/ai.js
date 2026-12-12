"use strict";
/* Own_LocalDB workbench - AI: the side dock (chat with memory + charts, "Do" for design/check/fix), Smart import, AI column, App Builder, project keys.
   The AI only ever proposes. You see a preview and press a button before anything is saved. AI text is shown as plain text, never run. */

/* ---- charts for the chat ---- */
const COLORS = ["#5b8cff", "#3ddc97", "#ffb454", "#ff6b6b", "#a78bfa", "#22c3dd", "#f472b6", "#a3e635"];
function drawChart(c) {
  const max = Math.max(...c.values.map(Math.abs), 0) || 1, W = 420, ink = {style: "fill:var(--ink)", "font-size": "12", "font-family": "Segoe UI,system-ui,sans-serif"};
  let svg;
  if (c.type === "pie") {
    const total = c.values.reduce((a, b) => a + b, 0); svg = sv("svg", {viewBox: "0 0 520 190", width: "100%", role: "img", "aria-label": c.value + " by " + c.label});
    let a0 = -Math.PI / 2;
    c.values.forEach((v, i) => {
      const a1 = a0 + v / total * Math.PI * 2, big = a1 - a0 > Math.PI ? 1 : 0, r = 85, cx = 95, cy = 95;
      const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0), x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
      svg.appendChild(c.values.length === 1 ? sv("circle", {cx, cy, r, fill: COLORS[0]}) : sv("path", {d: `M${cx},${cy} L${x0},${y0} A${r},${r} 0 ${big} 1 ${x1},${y1} Z`, fill: COLORS[i % 8], style: "stroke:var(--s2)"}));
      svg.appendChild(sv("rect", {x: 200, y: 10 + i * 20, width: 12, height: 12, rx: 2, fill: COLORS[i % 8]}));
      svg.appendChild(sv("text", Object.assign({x: 220, y: 21 + i * 20}, ink), short(c.labels[i], 22) + " - " + v + " (" + Math.round(v / total * 100) + "%)"));
      a0 = a1;
    });
    svg.setAttribute("viewBox", "0 0 520 " + Math.max(190, 20 + c.values.length * 20));
  } else if (c.type === "line") {
    const H = 200, L = 40, B = 30, n = c.values.length, min = Math.min(0, ...c.values), span = (Math.max(...c.values, 0) - min) || 1;
    svg = sv("svg", {viewBox: `0 0 ${W} ${H}`, width: "100%", role: "img", "aria-label": c.value + " by " + c.label});
    const X = i => L + (n === 1 ? 0 : i * (W - L - 16) / (n - 1)), Y = v => H - B - (v - min) / span * (H - B - 16);
    svg.appendChild(sv("line", {x1: L, y1: H - B, x2: W - 10, y2: H - B, style: "stroke:var(--line2)"}));
    svg.appendChild(sv("polyline", {points: c.values.map((v, i) => X(i) + "," + Y(v)).join(" "), fill: "none", stroke: COLORS[0], "stroke-width": 2.2}));
    c.values.forEach((v, i) => {
      svg.appendChild(sv("circle", {cx: X(i), cy: Y(v), r: 3.5, fill: COLORS[0]}));
      if (n <= 12 || i % Math.ceil(n / 10) === 0) svg.appendChild(sv("text", Object.assign({x: X(i), y: H - 12, "text-anchor": "middle"}, ink), short(c.labels[i], 10)));
    });
    svg.appendChild(sv("text", Object.assign({x: 4, y: 14}, ink), String(Math.max(...c.values))));
  } else {
    const rowH = 26, L = 105; svg = sv("svg", {viewBox: `0 0 ${W} ${c.values.length * rowH + 6}`, width: "100%", role: "img", "aria-label": c.value + " by " + c.label});
    c.values.forEach((v, i) => {
      const w = Math.max(2, Math.abs(v) / max * (W - L - 70));
      svg.appendChild(sv("text", Object.assign({x: L - 8, y: i * rowH + 18, "text-anchor": "end"}, ink), short(c.labels[i], 18)));
      svg.appendChild(sv("rect", {x: L, y: i * rowH + 4, width: w, height: 18, rx: 4, fill: COLORS[0]}));
      svg.appendChild(sv("text", Object.assign({x: L + w + 6, y: i * rowH + 18}, ink), String(v)));
    });
  }
  return h("div", {}, svg, h("div", {class: "faint", text: c.value + " by " + c.label}));
}

/* ---- the dock ---- */
const AI = {pane: "chat", chatId: null, chatDb: null, busy: false};
function initAi() {
  const dock = $("ai");
  const seg = h("div", {class: "seg", id: "aiSeg"}, h("button", {"data-p": "chat", class: "on", onclick: () => aiShow("chat"), text: "Chat"}), h("button", {"data-p": "do", onclick: () => aiShow("do"), text: "Do"}));
  dock.append(
    h("div", {class: "pane-h"}, ic("spark", "sm"), "AI assistant", h("span", {class: "spacer"}), h("button", {class: "btn ghost icon sm", "aria-label": "Close AI panel", onclick: () => aiToggle(false)}, ic("x", "sm"))),
    h("div", {class: "aitabs"}, seg, h("span", {class: "spacer"}), h("button", {class: "btn sm ghost", id: "aiNew", onclick: aiReset, text: "New chat"})),
    h("div", {class: "aipane", id: "aiChat"}, h("div", {class: "log", id: "chatLog"}), h("div", {class: "sugg", id: "chatSugg"}),
      h("div", {class: "aiin"}, h("input", {class: "inp", id: "chatIn", placeholder: "Ask about your data…", autocomplete: "off", "aria-label": "Ask about your data", onkeydown: e => { if (e.key === "Enter") chatSend(); }}),
        h("button", {class: "btn ai", id: "chatSend", onclick: chatSend, text: "Ask"}))),
    h("div", {class: "aipane hidden", id: "aiDo"}, h("div", {class: "log", id: "doLog"}), h("div", {class: "sugg", id: "doSugg"}),
      h("div", {class: "aiin"}, h("input", {class: "inp", id: "doIn", placeholder: "design a library with books and members", autocomplete: "off", "aria-label": "Tell the AI what to do", onkeydown: e => { if (e.key === "Enter") doSend(); }}),
        h("button", {class: "btn ai", id: "doSend", onclick: doSend, text: "Send"}))));
  drawSugg();
}
function aiToggle(on) {
  const open = on === undefined ? !$("body").classList.contains("ai-open") : on;
  $("body").classList.toggle("ai-open", open); store("xdb_ai_open", open ? "1" : "0");
  if (open && innerWidth < 980) $("body").classList.add("nav-off");
  if (open) { const i = AI.pane === "chat" ? $("chatIn") : $("doIn"); if (i) i.focus(); }
}
function aiShow(pane) {
  AI.pane = pane; aiToggle(true);
  [...$("aiSeg").children].forEach(b => b.classList.toggle("on", b.dataset.p === pane));
  $("aiChat").classList.toggle("hidden", pane !== "chat"); $("aiDo").classList.toggle("hidden", pane !== "do"); $("aiNew").classList.toggle("hidden", pane !== "chat");
  (pane === "chat" ? $("chatIn") : $("doIn")).focus();
}
function aiPrefill(pane, text) { aiShow(pane); const i = pane === "chat" ? $("chatIn") : $("doIn"); i.value = text; i.focus(); i.setSelectionRange(text.length, text.length); }
function bubble(log, who) { const b = h("div", {class: "bub " + who}); const box = $(log); box.appendChild(b); const e = box.querySelector(".aiempty"); if (e) e.remove(); box.scrollTop = box.scrollHeight; return b; }
function drawSugg() {
  const t = tablesOf()[0], chat = [];
  if (S.db) { chat.push("How many rows are in each table?"); if (t) { chat.push("Show the first 5 rows of " + t.name); chat.push("Count rows in " + t.name + " as a pie chart"); } chat.push("Draw the ER diagram"); }
  const box = clear($("chatSugg")); chat.forEach(q => box.appendChild(h("button", {text: q, onclick: () => { $("chatIn").value = q; chatSend(); }})));
  const log = $("chatLog");
  if (!log.children.length) log.appendChild(h("div", {class: "aiempty"}, h("div", {class: "spark"}, ic("spark", "lg")), h("b", {text: S.db ? "Ask " + S.db + " anything" : "Open a database first"}),
    h("div", {text: "English, Tamil or Tanglish. Follow-ups work: \"now only Salem\", \"show that as a bar chart\". The AI writes a read-only query. The numbers come from your database."})));
  const dsg = clear($("doSugg"));
  [["design a library system", "design a library with books, members and borrowing"], ["check my data", "check"], ["ask in words", "ask show all "], ["AI status", "ai status"]].forEach(([l, c]) => dsg.appendChild(h("button", {text: l, onclick: () => { $("doIn").value = c; $("doIn").focus(); }})));
  const dl = $("doLog"); if (!dl.children.length) dl.appendChild(h("div", {class: "aiempty"}, h("div", {class: "spark"}, ic("spark", "lg")), h("b", {text: "Let the AI do the work"}),
    h("div", {text: "Try: design …, ask …, check, fix, semantic …. The AI shows what it plans. Nothing changes until you press Yes."})));
}
async function aiReset() {
  if (AI.chatId && S.db) { try { await api(dbUrl() + "/chat/" + AI.chatId, {method: "DELETE"}); } catch (e) {} }
  AI.chatId = null; clear($("chatLog")); drawSugg();
}
function chatTable(d) {
  return h("div", {style: "margin-top:6px;border:1px solid var(--line);border-radius:6px;overflow:hidden;max-height:210px;display:flex"}, renderGrid(d.columns, d.rows, 50));
}
async function chatSend() {
  const input = $("chatIn"), text = input.value.trim(); if (!text || AI.busy) return;
  if (!S.db) { bubble("chatLog", "bot").textContent = "Open a database in the navigator first."; return; }
  if (AI.chatDb !== S.db) { AI.chatId = null; AI.chatDb = S.db; }
  bubble("chatLog", "me").textContent = text; input.value = "";
  if (/\b(er|erd|entity)\b.*diagram|\bdiagram\b|relationship/i.test(text) && text.length < 80) { bubble("chatLog", "bot").textContent = "Opening the ER diagram of " + S.db + "."; openDiagram(); return; }
  AI.busy = true; $("chatSend").disabled = true;
  const wait = bubble("chatLog", "bot"); wait.classList.add("wait"); wait.textContent = "Thinking… a local AI can take a little while.";
  try {
    const d = await api(dbUrl() + "/chat", {method: "POST", body: {question: text, chat_id: AI.chatId}});
    AI.chatId = d.chat_id; wait.classList.remove("wait");
    if (d.message) { wait.style.whiteSpace = "pre-wrap"; wait.textContent = d.message; }
    else {
      wait.textContent = ""; wait.appendChild(h("div", {text: d.answer || (d.total_rows + " row(s).")}));
      if (d.answer_note) wait.appendChild(h("div", {class: "faint", text: d.answer_note}));
      if (d.chart) wait.appendChild(drawChart(d.chart)); else if (d.chart_note) wait.appendChild(h("div", {class: "faint", text: d.chart_note}));
      if (d.columns.length) {
        wait.appendChild(chatTable(d));
        if (d.total_rows > d.rows.length || d.rows.length > 50) wait.appendChild(h("div", {class: "faint", text: "Showing " + Math.min(50, d.rows.length) + " of " + d.total_rows + " rows."}));
      }
      wait.appendChild(h("details", {}, h("summary", {text: "Query used"}), h("pre", {text: d.query}),
        h("div", {class: "row"}, h("button", {class: "btn sm", onclick: () => openQuery(d.query), text: "Open in query editor"}))));
    }
  } catch (err) { wait.classList.remove("wait"); wait.textContent = err.message; }
  AI.busy = false; $("chatSend").disabled = false; $("chatLog").scrollTop = $("chatLog").scrollHeight; input.focus();
}
async function doSend(textArg) {
  const input = $("doIn"), text = (typeof textArg === "string" ? textArg : input.value).trim(); if (!text || AI.busy) return;
  if (!S.db) { bubble("doLog", "bot").textContent = "Open a database in the navigator first."; return; }
  if (typeof textArg !== "string") { bubble("doLog", "me").textContent = text; input.value = ""; }
  AI.busy = true; $("doSend").disabled = true;
  const wait = bubble("doLog", "bot"); wait.classList.add("wait"); wait.textContent = "Working… a local AI can take a little while.";
  try {
    const d = await api("/api/console", {method: "POST", body: {mode: S.mode, command: text}});
    wait.classList.remove("wait"); wait.textContent = ""; wait.appendChild(h("pre", {text: d.output || "(done)"}));
    log(text, d.output || "(done)"); $("confirmBox").classList.toggle("hidden", !d.waiting_for_confirmation);
    if (d.waiting_for_confirmation) {
      const row = h("div", {class: "row"}, h("button", {class: "btn ai sm", text: "Yes, do it", onclick: async () => { row.remove(); await doSend("yes"); await refreshDbs(); await loadSchema(); }}),
        h("button", {class: "btn sm", text: "No", onclick: async () => { row.remove(); await doSend("no"); }}));
      wait.appendChild(row);
    } else if (/^(yes|y|ok)$/i.test(text)) { await refreshDbs(); await loadSchema(); }
  } catch (err) { wait.classList.remove("wait"); wait.textContent = err.message; }
  AI.busy = false; $("doSend").disabled = false; $("doLog").scrollTop = $("doLog").scrollHeight; $("doIn").focus();
}

/* ---- Smart import ---- */
function openImport(tableName) {
  let file = null, plan = null;
  const pre = h("pre", {class: "pre hidden"}), msg = h("div", {class: "msg"}), nameIn = h("input", {class: "inp", placeholder: "table name (optional)", value: tableName || "", autocomplete: "off"});
  const drop = h("div", {class: "drop", tabindex: "0", role: "button"}, h("div", {text: "Drop a .csv or .json file here, or click to choose"}), h("div", {class: "faint", text: "Up to 5 MB"}));
  const fileIn = h("input", {type: "file", accept: ".csv,.json,.txt,application/json,text/csv", class: "hidden"});
  const go = h("button", {class: "btn ai", disabled: true, text: "Preview"}), yes = h("button", {class: "btn primary hidden", text: "Import now"}), no = h("button", {class: "btn hidden", text: "Cancel"});
  const reset = () => { plan = null; pre.classList.add("hidden"); yes.classList.add("hidden"); no.classList.add("hidden"); };
  const pick = f => {
    reset(); if (!f) return; if (f.size > 5000000) { msg.textContent = "That file is over 5 MB."; return; }
    file = f; msg.textContent = ""; clear(drop).append(h("div", {text: f.name + " (" + Math.round(f.size / 1024) + " KB)"}), h("div", {class: "faint", text: "Click to choose another file"})); go.disabled = false;
  };
  drop.onclick = () => fileIn.click(); drop.onkeydown = e => { if (e.key === "Enter") fileIn.click(); };
  fileIn.onchange = () => pick(fileIn.files[0]);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); }; drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); pick(e.dataTransfer.files[0]); };
  const call = async confirmIt => api(dbUrl() + "/smart-import", {method: "POST", body: {filename: file.name, content: await file.text(), table: nameIn.value.trim() || null, plan: confirmIt ? plan : null, confirm: confirmIt}});
  go.onclick = async () => {
    if (!S.db) { msg.textContent = "Open a database first."; return; }
    msg.className = "msg ok"; msg.textContent = "Reading the file… the local AI can take a minute on a slow computer."; go.disabled = true;
    try { const d = await call(false); plan = d.plan; pre.textContent = d.text; pre.classList.remove("hidden"); yes.classList.remove("hidden"); no.classList.remove("hidden"); msg.textContent = ""; }
    catch (err) { msg.className = "msg"; msg.textContent = err.message; }
    go.disabled = !file;
  };
  const d = dialog("Smart import", [h("div", {class: "mute", text: "The AI suggests clean names and types. Plain code on this computer tidies the data. You see everything before it is saved."}), drop, fileIn, field("Table name", nameIn), msg, pre],
    {wide: true, ai: true, icon: "import", footer: close => [h("button", {class: "btn", onclick: close, text: "Close"}), no, yes, go]});
  no.onclick = () => { reset(); msg.className = "msg ok"; msg.textContent = "Cancelled. Nothing was saved."; };
  yes.onclick = async () => {
    try { const r = await call(true); toast("Imported " + r.imported + " row(s) into " + r.table + "."); d.close(); await loadSchema(); openTable(r.table); }
    catch (err) { msg.className = "msg"; msg.textContent = err.message; }
  };
}

/* ---- AI column ---- */
function openAiColumn(tableName) {
  if (!S.db || !tablesOf().length) { toast("Open a database that has a table first.", true); return; }
  let job = null, body = null;
  const tsel = h("select", {class: "inp", "aria-label": "Table"}, tablesOf().map(t => h("option", {value: t.name, selected: t.name === tableName, text: t.name})));
  if (!tableName && S.active && S.active.startsWith("table:")) tsel.value = S.active.slice(6);
  const nameIn = h("input", {class: "inp", placeholder: "e.g. mood", autocomplete: "off"}), what = h("input", {class: "inp", placeholder: "e.g. is this review happy, angry or neutral?", autocomplete: "off"});
  const colBox = h("div", {class: "chips"}); let using = new Set();
  const drawCols = () => { using = new Set(); clear(colBox); (tableDef(tsel.value) || {columns: []}).columns.forEach(c => colBox.appendChild(h("label", {class: "chk chip"}, h("input", {type: "checkbox", onchange: e => { if (e.target.checked) using.add(c.name); else using.delete(c.name); }}), c.name))); };
  tsel.onchange = drawCols; drawCols();
  const kind = h("select", {class: "inp", style: "width:170px", "aria-label": "Answer type"}, [["text", "short text"], ["number", "number"], ["labels", "one of these labels"]].map(([v, t]) => h("option", {value: v, text: t})));
  const labels = h("input", {class: "inp hidden", placeholder: "happy | angry | neutral", autocomplete: "off"}); kind.onchange = () => labels.classList.toggle("hidden", kind.value !== "labels");
  const pre = h("pre", {class: "pre hidden"}), msg = h("div", {class: "msg"}), bar = h("div", {class: "progress hidden"}, h("i")), status = h("div", {class: "faint"});
  const go = h("button", {class: "btn ai", text: "Preview 3 rows"}), yes = h("button", {class: "btn primary hidden", text: "Fill all rows"}), no = h("button", {class: "btn hidden", text: "Cancel"}), stop = h("button", {class: "btn danger hidden", text: "Stop"});
  const reset = () => { body = null; pre.classList.add("hidden"); yes.classList.add("hidden"); no.classList.add("hidden"); };
  const url = () => tblUrl(tsel.value) + "/ai-column";
  go.onclick = async () => {
    reset(); msg.className = "msg ok"; msg.textContent = "Asking the AI for 3 sample rows… this can take a minute on a slow computer."; go.disabled = true;
    body = {column: nameIn.value.trim(), using: [...using], instruction: what.value.trim(), kind: kind.value, labels: kind.value === "labels" ? labels.value.split("|").map(x => x.trim()).filter(Boolean) : null};
    try { const d = await api(url(), {method: "POST", body}); pre.textContent = d.text; pre.classList.remove("hidden"); yes.classList.remove("hidden"); no.classList.remove("hidden"); msg.textContent = ""; }
    catch (err) { msg.className = "msg"; msg.textContent = err.message; body = null; }
    go.disabled = false;
  };
  no.onclick = () => { reset(); msg.className = "msg ok"; msg.textContent = "Cancelled. Nothing was changed."; };
  async function poll() {
    if (!job) return;
    try {
      const v = await api("/api/ai-jobs/" + job); bar.firstChild.style.width = (v.total ? v.done / v.total * 100 : 0) + "%"; status.textContent = v.done + " of " + v.total + " rows";
      if (v.state === "running") { setTimeout(poll, 1000); return; }
      job = null; bar.classList.add("hidden"); stop.classList.add("hidden"); reset(); msg.className = v.state === "done" ? "msg ok" : "msg"; msg.textContent = v.message;
      if (v.state === "done") { toast(v.message); await loadSchema(); S.tabs.filter(t => t.kind === "table").forEach(t => t.refresh && t.refresh()); }
    } catch (err) { job = null; msg.className = "msg"; msg.textContent = err.message; }
  }
  yes.onclick = async () => {
    if (!body) return;
    try { const d = await api(url(), {method: "POST", body: Object.assign({confirm: true}, body)}); job = d.job; yes.classList.add("hidden"); no.classList.add("hidden"); bar.classList.remove("hidden"); stop.classList.remove("hidden"); msg.textContent = ""; poll(); }
    catch (err) { msg.className = "msg"; msg.textContent = err.message; }
  };
  stop.onclick = async () => { if (job) { try { await api("/api/ai-jobs/" + job, {method: "DELETE"}); } catch (e) {} } };
  dialog("AI column", [h("div", {class: "mute", text: "The AI reads some columns and writes a new one for every row. You see 3 sample answers before it touches the rest. Runs on your computer with Ollama."}),
    field("Table", tsel), field("New column name", nameIn), field("Columns the AI reads", colBox), field("What should the AI do?", what), field("Answer type", h("div", {class: "rowline"}, kind, labels)), msg, pre, bar, status],
    {wide: true, ai: true, icon: "column", footer: close => [h("button", {class: "btn", onclick: close, text: "Close"}), stop, no, yes, go]});
}

/* ---- App Builder ---- */
function openBuilder() {
  let plan = null;
  const nameIn = h("input", {class: "inp", placeholder: "e.g. library", autocomplete: "off"}), desc = h("textarea", {class: "inp", rows: "3", placeholder: "e.g. books, members and who borrowed which book"});
  const pre = h("pre", {class: "pre hidden"}), msg = h("div", {class: "msg"}), done = h("div", {class: "keybox hidden"});
  const go = h("button", {class: "btn ai", text: "Design it"}), yes = h("button", {class: "btn primary hidden", text: "Create the app"}), no = h("button", {class: "btn hidden", text: "Cancel"});
  const reset = () => { plan = null; pre.classList.add("hidden"); yes.classList.add("hidden"); no.classList.add("hidden"); };
  go.onclick = async () => {
    reset(); done.classList.add("hidden"); msg.className = "msg ok"; msg.textContent = "The AI is designing your tables… a local model can take a minute."; go.disabled = true;
    try { const d = await api("/api/app-builder/preview", {method: "POST", body: {name: nameIn.value.trim(), description: desc.value.trim()}}); plan = d.plan; pre.textContent = d.text; pre.classList.remove("hidden"); yes.classList.remove("hidden"); no.classList.remove("hidden"); msg.textContent = ""; }
    catch (err) { msg.className = "msg"; msg.textContent = err.message; }
    go.disabled = false;
  };
  no.onclick = () => { reset(); msg.className = "msg ok"; msg.textContent = "Cancelled. Nothing was created."; };
  yes.onclick = async () => {
    if (!plan) return;
    try {
      const d = await api("/api/app-builder/create", {method: "POST", body: {plan}}); reset(); msg.textContent = ""; clear(done).classList.remove("hidden");
      done.append(h("div", {text: "Created database " + d.database + " with tables: " + d.tables.join(", ") + "."}), h("a", {href: d.path, target: "_blank", rel: "noopener", style: "color:var(--accent);font-weight:600", text: "Open your app"}),
        h("div", {class: "faint", text: "Its files are in your Downloads/apps folder. The project key is inside config.js and visitors of a public site can read it, so use a read key there."}));
      await refreshDbs();
    } catch (err) { msg.className = "msg"; msg.textContent = err.message; }
  };
  dialog("App Builder", [h("div", {class: "mute", text: "The AI designs the tables. You review them. Then it creates the database, a project key and a starter web page (list, search, add, edit, delete) you can open right away."}),
    field("App name", nameIn), field("Describe it", desc), msg, pre, done], {wide: true, ai: true, icon: "app", footer: close => [h("button", {class: "btn", onclick: close, text: "Close"}), no, yes, go]});
}

/* ---- project keys ---- */
function openKeys() {
  const list = h("div", {class: "keybox"}), shown = h("pre", {class: "pre hidden"}), msg = h("div", {class: "msg"});
  const dbSel = h("select", {class: "inp", "aria-label": "Database"}), acc = h("select", {class: "inp", style: "width:110px", "aria-label": "Access"}, [h("option", {value: "write", text: "write"}), h("option", {value: "read", text: "read"})]);
  const label = h("input", {class: "inp", placeholder: "label, e.g. my react app", autocomplete: "off", style: "flex:2"});
  async function refresh() {
    try {
      const dbs = await api("/api/databases"); clear(dbSel); dbs.forEach(d => dbSel.appendChild(h("option", {text: d.name, selected: d.name === S.db})));
      const keys = await api("/api/keys"); clear(list);
      if (!keys.length) list.appendChild(h("div", {class: "mute", text: "No keys yet."}));
      keys.forEach(k => list.appendChild(h("div", {class: "keyrow"}, h("span", {class: "mono", text: "#" + k.id + " " + k.prefix}), h("span", {text: k.name + " · " + k.database}), h("span", {class: "badge", text: k.access}),
        k.revoked ? h("span", {class: "badge", text: "revoked"}) : null, h("span", {class: "spacer"}),
        k.revoked ? null : h("button", {class: "btn sm danger", text: "Revoke", onclick: async () => { if (confirm("Apps using this key will stop working. Revoke it?")) { await api("/api/keys/" + k.id, {method: "DELETE"}); refresh(); } }}))));
    } catch (err) { msg.textContent = err.message; }
  }
  const make = async () => {
    msg.textContent = ""; shown.classList.add("hidden");
    try {
      const k = await api("/api/keys", {method: "POST", body: {name: label.value, database: dbSel.value, access: acc.value}});
      shown.textContent = "Copy this now. It cannot be shown again.\n\n" + k.key + "\n\nVITE_XDB_URL=" + location.origin + "\nVITE_XDB_KEY=" + k.key + "\nVITE_XDB_DB=" + k.database;
      shown.classList.remove("hidden"); label.value = ""; refresh();
    } catch (err) { msg.textContent = err.message; }
  };
  dialog("Project keys", [h("div", {class: "mute", text: "A key lets one app use one database without your password. Put it in your React or Flutter app's settings. Use read keys on public websites."}),
    h("div", {class: "rowline"}, dbSel, acc, label, h("button", {class: "btn primary", onclick: make, text: "Create key"})), msg, shown, list], {wide: true, icon: "lock"});
  refresh();
}
