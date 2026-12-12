"use strict";
/* Own_LocalDB workbench - views: overview, table (data editor + structure), query editor, table designer, SQL export. */

/* ======================= overview ======================= */
function buildHome(tab) { tab.panel.classList.add("scroll"); tab.refresh = () => refreshHome(); refreshHome(); }
function toolCard(icon, title, sub, run, ai) {
  return h("button", {class: "ai-card" + (ai ? "" : " tool"), onclick: run}, ic(icon, "lg"), h("div", {}, h("b", {text: title}), h("span", {text: sub})));
}
function refreshHome() {
  const tab = S.tabs.find(t => t.id === "home:main"); if (!tab) return;
  const root = h("div", {class: "ov"}); clear(tab.panel).appendChild(root);
  if (!S.db || !S.schema) {
    root.appendChild(h("h1", {text: "Welcome" + (S.user ? ", " + S.user : "")}));
    root.appendChild(h("div", {class: "mute", text: "Pick a database in the navigator, or start something new."}));
    root.appendChild(h("div", {class: "ai-strip"},
      toolCard("db", "New database", "An empty place for your tables.", newDb),
      toolCard("import", "Smart import", "Drop a messy CSV or JSON. The AI names and cleans it.", () => openImport(), true),
      toolCard("app", "App Builder", "Describe an app. Get tables and a working web page.", () => openBuilder(), true)));
    if (S.dbs.length) {
      root.appendChild(h("div", {}, h("h2", {text: "Your databases"}), h("div", {class: "tbl-list"}, S.dbs.map(d =>
        h("button", {class: "tcard", onclick: () => openDb(d.name)}, h("div", {class: "hd", style: "background:" + tint(d.name)}), h("div", {class: "bd"}, h("b", {text: d.name}), h("span", {text: d.type.toUpperCase() + " database"})))))));
    }
    return;
  }
  const d = S.schema, rows = d.tables.reduce((a, t) => a + t.rows, 0), cols = d.tables.reduce((a, t) => a + t.columns.length, 0);
  root.appendChild(h("h1", {}, ic("db", "lg"), S.db));
  root.appendChild(h("div", {class: "stats"}, [["Tables", d.tables.length], ["Columns", cols], ["Rows", rows], ["Guessed links", d.relations.length]].map(([k, v]) => h("div", {}, h("b", {text: v.toLocaleString()}), k))));
  root.appendChild(h("div", {}, h("h2", {text: "Work with the AI"}), h("div", {class: "ai-strip"},
    toolCard("chat", "Ask in plain words", "\"How many people per city?\" with charts.", () => aiShow("chat"), true),
    toolCard("spark", "Design with AI", "Describe tables. Review. Create.", () => aiPrefill("do", "design "), true),
    toolCard("import", "Smart import", "Clean a messy file into a table.", () => openImport(), true),
    toolCard("column", "AI column", "Add a column the AI fills in row by row.", () => openAiColumn(), true),
    toolCard("app", "App Builder", "Tables plus a working web page.", () => openBuilder(), true))));
  root.appendChild(h("div", {}, h("h2", {text: "Workbench"}), h("div", {class: "ai-strip"},
    toolCard("diagram", "ER diagram", "Reverse-engineer this database into a picture.", () => openDiagram()),
    toolCard("design", "Design a table", "Pick columns visually. See the command.", () => openDesigner()),
    toolCard("query", "Query editor", "Write queries. Keep a history.", () => openQuery(d.tables[0] ? "select * from " + d.tables[0].name + " limit 50" : "")),
    toolCard("export", "Export SQL", "CREATE TABLE for PostgreSQL, MySQL, SQLite.", () => openExport()))));
  if (d.tables.length >= 2 && rows > 0) {
    const max = Math.max(...d.tables.map(t => t.rows), 1);
    root.appendChild(h("div", {}, h("h2", {text: "Rows per table"}), h("div", {class: "bars"}, d.tables.map(t =>
      h("div", {class: "b"}, h("span", {text: t.name}), h("span", {}, h("i", {style: "width:" + Math.max(1, t.rows / max * 100) + "%;background:" + tint(t.name)})), h("span", {text: t.rows.toLocaleString()}))))));
  }
  root.appendChild(h("div", {}, h("h2", {text: "Tables"}),
    d.tables.length ? h("div", {class: "tbl-list"}, d.tables.map(t => h("button", {class: "tcard", onclick: () => openTable(t.name)},
      h("div", {class: "hd", style: "background:" + tint(t.name)}), h("div", {class: "bd"}, h("b", {text: t.name}),
        h("span", {text: t.columns.length + " columns · " + t.rows.toLocaleString() + " rows"}),
        h("span", {text: (S.schema.relations.filter(r => r.from_table === t.name).map(r => "→ " + r.to_table).join("  ") || " ")}))))) :
      h("div", {class: "mute", text: "No tables yet. Try Design a table, Smart import, or ask the AI to design it."})));
}

/* ======================= table: data editor + structure ======================= */
const NUM = new Set(["INT", "FLOAT"]);
function parseValue(s, type, old) {
  if (s === "" && (old === null || old === undefined || type !== "TEXT")) return null;
  if (type === "INT") { if (!/^-?\d+$/.test(s.trim())) throw new Error("Enter a whole number."); return Number(s); }
  if (type === "FLOAT") { if (s.trim() === "" || isNaN(Number(s))) throw new Error("Enter a number."); return Number(s); }
  if (type === "BOOL") { if (s === "true") return true; if (s === "false") return false; throw new Error("Enter true or false."); }
  return s;
}
const litWhere = (col, v) => col + " = " + (typeof v === "number" ? String(v) : "'" + String(v).replace(/'/g, "''") + "'");
function openTable(name, sub) { const t = openTab("table", name, name, "table", buildTable); if (sub && t.setSub) t.setSub(sub); return t; }

function buildTable(tab) {
  const name = tab.key, st = tab.st = {offset: 0, limit: 50, order: null, where: "", total: 0, sub: "data"};
  const def = () => tableDef(name), pkCol = () => { const d = def(); const c = d && d.columns.find(x => x.pk); return c ? c.name : null; };
  const seg = h("div", {class: "seg"}, h("button", {class: "on", onclick: () => tab.setSub("data"), text: "Data"}), h("button", {onclick: () => tab.setSub("structure"), text: "Structure"}));
  const whereIn = h("input", {class: "inp", placeholder: "Filter, e.g. age > 18", "aria-label": "Filter rows", spellcheck: "false"});
  const note = h("div", {class: "note bad hidden"});
  const body = h("div", {style: "display:flex;flex-direction:column;flex:1;min-height:0"});
  const addBtn = h("button", {class: "btn sm", onclick: () => addRow()}, ic("plus", "sm"), "Add row");
  tab.panel.append(h("div", {class: "toolbar"}, seg, whereIn,
    h("button", {class: "btn sm", onclick: () => { st.where = whereIn.value.trim(); st.offset = 0; load(); }, text: "Filter"}),
    h("button", {class: "btn sm ghost icon", title: "Reload", "aria-label": "Reload", onclick: () => load()}, ic("refresh", "sm")), h("span", {class: "spacer"}), addBtn,
    h("button", {class: "btn sm", onclick: () => openQuery("select * from " + name + " limit 50")}, ic("query", "sm"), "Query"),
    h("button", {class: "btn sm", onclick: () => openAiColumn(name)}, ic("column", "sm"), "AI column")), note, body);
  whereIn.addEventListener("keydown", e => { if (e.key === "Enter") { st.where = whereIn.value.trim(); st.offset = 0; load(); } });
  tab.setSub = s => { st.sub = s; [...seg.children].forEach((b, i) => b.classList.toggle("on", (i === 0) === (s === "data"))); whereIn.classList.toggle("hidden", s !== "data"); addBtn.classList.toggle("hidden", s !== "data"); load(); };
  tab.refresh = () => load(); tab.onSchema = () => { if (S.tabs.includes(tab)) { if (!def()) closeTab(tab.id); else if (st.sub === "structure") drawStructure(); } };

  async function load() {
    if (st.sub === "structure") { drawStructure(); return; }
    note.classList.add("hidden");
    try {
      const q = "?limit=" + st.limit + "&offset=" + st.offset + (st.order ? "&order=" + enc(st.order) : "") + (st.where ? "&where=" + enc(st.where) : "");
      const d = await api(tblUrl(name) + "/rows" + q); st.total = d.total; drawData(d);
    } catch (err) { note.textContent = err.message; note.classList.remove("hidden"); }
  }
  function drawData(d) {
    clear(body); const df = def(), pk = pkCol(), editable = S.mode === "nosql" ? d.columns.includes("id") : !!pk, keyName = S.mode === "nosql" ? "id" : pk;
    if (!editable) body.appendChild(h("div", {class: "note", text: "This table has no primary key, so rows cannot be edited safely here. Create tables with an id INT PRIMARY KEY column to edit in the grid."}));
    if (!d.rows.length) {
      body.appendChild(h("div", {class: "emptyv"}, h("h3", {text: st.where ? "No rows match this filter" : "This table is empty"}),
        h("div", {text: st.where ? "Change the filter or clear it." : "Add a row, import a file, or let the AI help."}),
        h("div", {class: "rowline"}, h("button", {class: "btn primary", onclick: () => addRow(), text: "Add row"}), h("button", {class: "btn ai", onclick: () => openImport(name), text: "Smart import"}))));
      return;
    }
    const typeOf = c => { const x = df && df.columns.find(k => k.name === c); return x ? x.type : "TEXT"; };
    const th = h("tr", {}, h("th", {class: "rn", text: "#"}), d.columns.map(c => {
      const mark = st.order === c ? "▲" : st.order === "-" + c ? "▼" : "";
      return h("th", {class: "sortable", title: "Sort by " + c, onclick: () => { st.order = st.order === c ? "-" + c : st.order === "-" + c ? null : c; st.offset = 0; load(); }},
        c === keyName ? ic("key", "sm") : null, c, h("span", {class: "ty", text: typeOf(c)}), mark ? h("span", {class: "srt", text: mark}) : null);
    }), editable ? h("th", {style: "width:34px"}) : null);
    const tb = h("tbody");
    d.rows.forEach((r, i) => {
      const tr = h("tr", {}, h("td", {class: "rn", text: st.offset + i + 1}), d.columns.map(c => {
        const v = r[c], td = h("td", {class: (v === null || v === undefined ? "null " : "") + (typeof v === "number" ? "num" : ""), title: cell(v), text: cell(v)});
        td.addEventListener("dblclick", () => beginEdit(td, r, c, typeOf(c), editable, keyName));
        return td;
      }), editable ? h("td", {class: "act"}, h("button", {title: "Delete this row", "aria-label": "Delete this row", onclick: () => delRow(r, keyName)}, ic("trash", "sm"))) : null);
      tb.appendChild(tr);
    });
    const tbl = h("table", {class: "dg"}, h("thead", {}, th), tb);
    body.appendChild(h("div", {class: "gridbox"}, tbl));
    const last = Math.min(st.offset + st.limit, st.total);
    body.appendChild(h("div", {class: "pager"}, h("span", {text: (st.offset + 1) + "–" + last + " of " + st.total.toLocaleString() + " rows"}), h("span", {class: "faint", text: editable ? "Double-click a cell to edit." : ""}), h("span", {class: "spacer"}),
      h("label", {class: "mute"}, "Rows per page ", h("select", {class: "inp", style: "width:70px;display:inline-block", onchange: e => { st.limit = +e.target.value; st.offset = 0; load(); }},
        [25, 50, 100, 200].map(n => h("option", {value: String(n), selected: n === st.limit, text: n})))),
      h("button", {class: "btn sm", disabled: st.offset === 0, onclick: () => { st.offset = Math.max(0, st.offset - st.limit); load(); }, text: "Previous"}),
      h("button", {class: "btn sm", disabled: st.offset + st.limit >= st.total, onclick: () => { st.offset += st.limit; load(); }, text: "Next"})));
  }
  function beginEdit(td, r, c, type, editable, keyName) {
    if (!editable) { toast("This table has no primary key, so it is read-only here.", true); return; }
    if (c === keyName) { toast("Primary keys are not edited in the grid.", true); return; }
    if (type === "LIST" || type === "OBJECT") { toast("Lists and objects are edited with the Query editor or the console.", true); return; }
    const old = r[c], inp = h("input", {value: old === null || old === undefined ? "" : cell(old), "aria-label": "Edit " + c});
    td.className = "edit"; clear(td).appendChild(inp); inp.focus(); inp.select();
    let done = false;
    const back = saved => { td.className = (r[c] === null || r[c] === undefined ? "null " : "") + (typeof r[c] === "number" ? "num " : "") + (saved ? "saved" : ""); td.title = cell(r[c]); td.textContent = cell(r[c]); };
    const finish = async save => {
      if (done) return; done = true;
      if (!save) { back(false); return; }
      try {
        const val = parseValue(inp.value, type, old);
        if (val === old) { back(false); return; }
        await api(tblUrl(name) + "/rows?where=" + enc(litWhere(keyName, r[keyName])), {method: "PATCH", body: {set: {[c]: val}}});
        r[c] = val; back(true);
      } catch (err) { toast(err.message, true); back(false); }
    };
    inp.addEventListener("keydown", e => { if (e.key === "Enter") finish(true); else if (e.key === "Escape") finish(false); });
    inp.addEventListener("blur", () => finish(true));
  }
  function delRow(r, keyName) {
    const label = keyName + " = " + cell(r[keyName]);
    const d = dialog("Delete this row?", [h("div", {text: "Row where " + label + " will be removed from " + name + ". This cannot be undone."})], {footer: close => [
      h("button", {class: "btn", onclick: close, text: "Cancel"}),
      h("button", {class: "btn danger", text: "Delete row", onclick: async () => {
        try { await api(tblUrl(name) + "/rows?where=" + enc(litWhere(keyName, r[keyName])), {method: "DELETE"}); close(); toast("Row deleted."); await load(); loadSchema(); } catch (err) { toast(err.message, true); }
      }})]});
  }
  function addRow() {
    const df = def(); if (!df) return;
    const cols = S.mode === "nosql" ? df.columns.filter(c => c.name !== "id") : df.columns.filter(c => !c.auto);
    const inputs = cols.map(c => ({c, inp: h("input", {class: "inp", placeholder: c.type + (c.not_null ? " · required" : "") + (c.unique ? " · unique" : ""), autocomplete: "off", spellcheck: "false"})}));
    const msg = h("div", {class: "msg"});
    const save = async close => {
      const values = {};
      try {
        inputs.forEach(({c, inp}) => { if (inp.value === "") return; values[c.name] = parseValue(inp.value, c.type); });
        if (!Object.keys(values).length) throw new Error("Fill in at least one field.");
        await api(tblUrl(name) + "/rows", {method: "POST", body: {values}}); close(); toast("Row added."); await load(); loadSchema();
      } catch (err) { msg.textContent = err.message; }
    };
    const d = dialog("Add a row to " + name, [inputs.map(({c, inp}) => field(c.name, inp)), h("div", {class: "faint", text: "Leave a field empty to use its default or auto number."}), msg],
      {icon: "table", footer: close => [h("button", {class: "btn", onclick: close, text: "Cancel"}), h("button", {class: "btn primary", text: "Add row", onclick: () => save(close)})]});
    d.box.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(d.close); });
  }
  function drawStructure() {
    clear(body); const df = def(); if (!df) return;
    const rels = S.schema.relations, out = rels.filter(r => r.from_table === name), inc = rels.filter(r => r.to_table === name);
    const root = h("div", {class: "struct", style: "overflow:auto;flex:1"});
    root.appendChild(h("div", {}, h("h3", {text: "Columns"}), h("table", {class: "tbl"},
      h("thead", {}, h("tr", {}, ["Name", "Type", "Rules"].map(x => h("th", {text: x})))),
      h("tbody", {}, df.columns.map(c => h("tr", {}, h("td", {class: "mono", text: c.name}), h("td", {class: "mono", text: c.type}),
        h("td", {}, h("span", {class: "rowline"}, c.pk ? h("span", {class: "badge pk", text: "primary key"}) : null, c.auto ? h("span", {class: "badge", text: "auto number"}) : null,
          c.not_null && !c.pk ? h("span", {class: "badge", text: "required"}) : null, c.unique && !c.pk ? h("span", {class: "badge", text: "unique"}) : null,
          out.some(r => r.from_column === c.name) ? h("span", {class: "badge fk", text: "links to " + out.find(r => r.from_column === c.name).to_table}) : null))))))));
    if (S.mode === "sql") {
      const sel = h("select", {class: "inp", style: "width:180px", "aria-label": "Column to index"}, df.columns.map(c => h("option", {text: c.name})));
      root.appendChild(h("div", {}, h("h3", {text: "Indexes"}),
        df.indexes.length ? h("div", {class: "chips", style: "margin-bottom:10px"}, df.indexes.map(i => h("span", {class: "chip", text: i}))) : h("div", {class: "mute", style: "margin-bottom:10px", text: "No extra indexes. An index makes searches on a column faster."}),
        h("div", {class: "rowline"}, sel, h("button", {class: "btn", text: "Add index", onclick: async () => {
          try { await exec("index " + name + " (" + sel.value + ")"); toast("Index added on " + sel.value + "."); await loadSchema(); } catch (err) { toast(err.message, true); } }}))));
    }
    if (out.length || inc.length) root.appendChild(h("div", {}, h("h3", {text: "Links (guessed from column names)"}),
      h("div", {class: "keybox"}, out.map(r => h("div", {text: r.from_column + " → " + r.to_table + "." + r.to_column + " (" + r.kind + ")"})), inc.map(r => h("div", {text: r.from_table + "." + r.from_column + " → this table (" + r.kind + ")"})))));
    root.appendChild(h("div", {}, h("h3", {text: "Danger zone"}), h("button", {class: "btn danger", onclick: () => dropTable(name)}, ic("trash", "sm"), "Drop table…")));
    body.appendChild(root);
  }
  tab.setSub("data");
}

/* ======================= query editor ======================= */
let qCount = 0;
const histLoad = () => { try { return JSON.parse(store("xdb_qhist") || "[]"); } catch (e) { return []; } };
function histAdd(q) { const x = histLoad().filter(v => v !== q); x.unshift(q); store("xdb_qhist", JSON.stringify(x.slice(0, 30))); }
function openQuery(text) {
  const t = openTab("query", "q" + (++qCount), "Query " + qCount, "query", buildQuery);
  if (text) t.setText(text); return t;
}
function buildQuery(tab) {
  const ta = h("textarea", {spellcheck: "false", "aria-label": "Query", placeholder: "select * from students where age > 18\n\nCtrl + Enter runs it.", rows: "6"});
  const gut = h("div", {class: "gut", "aria-hidden": "true", text: "1"});
  const info = h("div", {class: "qinfo", text: "Write a query and press Run."}), out = h("div", {class: "qout"});
  const lines = () => { const n = Math.max(6, ta.value.split("\n").length); gut.textContent = Array.from({length: n}, (_, i) => i + 1).join("\n"); };
  ta.addEventListener("input", lines); ta.addEventListener("scroll", () => { gut.scrollTop = ta.scrollTop; });
  tab.setText = v => { ta.value = v; lines(); ta.focus(); };
  const setInfo = (txt, kind) => { info.className = "qinfo " + (kind || ""); info.textContent = txt; };
  async function go(prefix) {
    let q = ta.value.trim(); if (!q) return; if (!S.db) { setInfo("Open a database first.", "bad"); return; }
    if (prefix) q = prefix + q.replace(/;\s*$/, "");
    const t0 = performance.now(); clear(out); setInfo("Running…");
    try {
      const d = await exec(q), ms = Math.round(performance.now() - t0);
      if (d.rows && d.columns) { out.appendChild(renderGrid(d.columns, d.rows)); out.firstChild.style.height = "100%"; setInfo(d.rows.length + " row(s) in " + ms + " ms", "ok"); }
      else { out.appendChild(h("pre", {text: d.output || "(done)"})); setInfo("Done in " + ms + " ms", "ok"); }
      $("stInfo").textContent = "Last query: " + ms + " ms";
      if (!prefix) histAdd(q);
      if (!/^\s*(select|explain|describe|show|count)\b/i.test(q)) { await loadSchema(); S.tabs.filter(x => x.kind === "table").forEach(x => x.refresh && x.refresh()); }
    } catch (err) { setInfo(err.message, "bad"); }
  }
  ta.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } });
  const chips = () => h("span", {class: "chips"}, tablesOf().slice(0, 6).map(t => h("button", {class: "chip", title: "Insert a select for " + t.name, onclick: () => tab.setText("select * from " + t.name + " limit 50"), text: t.name})));
  const bar = h("div", {class: "toolbar"},
    h("button", {class: "btn primary", onclick: () => go()}, ic("play", "sm"), "Run"),
    h("button", {class: "btn", onclick: () => go("explain "), text: "Explain"}),
    h("button", {class: "btn", onclick: e => { const r = e.currentTarget.getBoundingClientRect(); const hs = histLoad();
      menu(r.left, r.bottom + 4, hs.length ? hs.slice(0, 12).map(q => ({label: short(q.replace(/\s+/g, " "), 52), run: () => tab.setText(q)})).concat(["-", {label: "Clear history", icon: "trash", run: () => { store("xdb_qhist", "[]"); toast("History cleared."); }}]) : [{label: "Nothing yet", run: () => {}}]); }, text: "History"}),
    h("button", {class: "btn ai", onclick: () => aiPrefill("do", "ask "), title: "Describe what you want. The AI writes the query."}, ic("spark", "sm"), "Write it with AI"),
    h("span", {class: "spacer"}), h("span", {class: "mute", text: "Tables:"}), chips());
  tab.onSchema = () => { const old = bar.lastChild; bar.replaceChild(chips(), old); };
  tab.panel.append(bar, h("div", {class: "qsplit"}, h("div", {class: "qed"}, gut, ta), h("div", {class: "qres"}, info, out)));
  lines();
}

/* ======================= table designer (forward engineering, visual) ======================= */
const TEMPLATES = {
  "People": {name: "people", cols: [["id", "INT", "pk"], ["name", "TEXT", "nn"], ["email", "TEXT", "uq"], ["created_at", "TIMESTAMP", "now"]]},
  "Products": {name: "products", cols: [["id", "INT", "pk"], ["name", "TEXT", "nn"], ["price", "FLOAT"], ["in_stock", "INT"]]},
  "Notes": {name: "notes", cols: [["id", "INT", "pk"], ["title", "TEXT", "nn"], ["body", "TEXT"], ["created_at", "TIMESTAMP", "now"]]}
};
function openDesigner() { return openTab("designer", "new", "Table designer", "design", buildDesigner); }
function buildDesigner(tab) {
  const blank = () => ({name: "", type: "TEXT", pk: false, auto: false, nn: false, uq: false, def: ""});
  let rows = [Object.assign(blank(), {name: "id", type: "INT", pk: true, auto: true}), blank()];
  const nameIn = h("input", {class: "inp", placeholder: S.mode === "sql" ? "table name, e.g. students" : "collection name, e.g. students", style: "max-width:280px", "aria-label": "Table name", autocomplete: "off"});
  const colBox = h("div"), preview = h("pre", {class: "code wrap"}), msg = h("div", {class: "msg"});
  const command = () => {
    if (S.mode !== "sql") return "make " + (nameIn.value.trim() || "collection_name");
    const parts = rows.filter(r => r.name.trim()).map(r => {
      const b = [r.name.trim(), r.type]; if (r.pk) b.push("PRIMARY KEY"); if (r.auto) b.push("AUTO_INCREMENT"); if (r.nn && !r.pk) b.push("NOT NULL"); if (r.uq && !r.pk) b.push("UNIQUE");
      if (r.def !== "") b.push("DEFAULT " + (r.def.toLowerCase() === "now" && r.type === "TIMESTAMP" ? "NOW" : NUM.has(r.type) && r.def.trim() !== "" && !isNaN(Number(r.def)) ? r.def.trim() : "'" + r.def.replace(/'/g, "''") + "'"));
      return b.join(" ");
    });
    return "make " + (nameIn.value.trim() || "table_name") + " (" + parts.join(", ") + ")";
  };
  const showCmd = () => { clear(preview).appendChild(highlight(command())); };
  function draw() {
    clear(colBox); if (S.mode !== "sql") { showCmd(); return; }
    rows.forEach((r, i) => {
      const name = h("input", {class: "inp", placeholder: "column name", value: r.name, "aria-label": "Column name", autocomplete: "off", oninput: e => { r.name = e.target.value; showCmd(); }});
      const type = h("select", {class: "inp", "aria-label": "Type", onchange: e => { r.type = e.target.value; if (r.type !== "INT") r.auto = false; draw(); }}, ["INT", "FLOAT", "TEXT", "TIMESTAMP"].map(t => h("option", {selected: t === r.type, text: t})));
      const chk = (k, label, disabled) => h("label", {class: "chk"}, h("input", {type: "checkbox", checked: r[k], disabled, onchange: e => {
        r[k] = e.target.checked; if (k === "pk" && r.pk) rows.forEach(o => { if (o !== r) { o.pk = false; o.auto = false; } }); if (k === "pk" && !r.pk) r.auto = false; draw(); }}), label);
      colBox.appendChild(h("div", {class: "colrow"}, name, type,
        h("button", {class: "btn ghost icon sm", "aria-label": "Remove column", onclick: () => { rows.splice(i, 1); draw(); }}, ic("x", "sm")),
        h("div", {class: "opts"}, chk("pk", "Primary key"), chk("auto", "Auto number", !(r.type === "INT" && r.pk)), chk("nn", "Required"), chk("uq", "Unique"),
          h("input", {class: "inp", style: "width:120px;flex:none", placeholder: r.type === "TIMESTAMP" ? "default: now" : "default value", value: r.def, "aria-label": "Default", oninput: e => { r.def = e.target.value; showCmd(); }}))));
    });
    showCmd();
  }
  nameIn.addEventListener("input", showCmd);
  const create = async () => {
    msg.textContent = ""; if (!S.db) { msg.textContent = "Open a database first."; return; }
    if (!nameIn.value.trim()) { msg.textContent = "Give the table a name."; return; }
    try {
      const d = await exec(command()); toast(d.output || "Table created."); const made = nameIn.value.trim();
      rows = [Object.assign(blank(), {name: "id", type: "INT", pk: true, auto: true}), blank()]; nameIn.value = ""; draw(); await loadSchema(); openTable(made);
    } catch (err) { msg.textContent = err.message; }
  };
  const tpl = h("span", {class: "chips"}, Object.keys(TEMPLATES).map(k => h("button", {class: "chip", onclick: () => {
    const t = TEMPLATES[k]; nameIn.value = t.name;
    rows = t.cols.map(c => Object.assign(blank(), {name: c[0], type: c[1], pk: c[2] === "pk", auto: c[2] === "pk", nn: c[2] === "nn", uq: c[2] === "uq", def: c[2] === "now" ? "now" : ""})); draw(); }, text: k})));
  tab.panel.append(h("div", {class: "toolbar"}, h("b", {text: "Design a table"}), h("span", {class: "mute", text: "Start from:"}), S.mode === "sql" ? tpl : null, h("span", {class: "spacer"}),
    h("button", {class: "btn ai", onclick: () => aiPrefill("do", "design "), title: "Describe your tables in words"}, ic("spark", "sm"), "Design with AI")),
    h("div", {class: "split2"},
      h("div", {}, h("div", {class: "field", style: "margin-bottom:14px"}, h("label", {text: S.mode === "sql" ? "Table name" : "Collection name"}), nameIn),
        S.mode === "sql" ? [colBox, h("div", {class: "rowline", style: "margin-top:12px"}, h("button", {class: "btn", onclick: () => { rows.push(blank()); draw(); }}, ic("plus", "sm"), "Add column"))] :
          h("div", {class: "mute", text: "NoSQL collections have no fixed columns. Create the collection here, then add documents in the grid or with the console."})),
      h("div", {}, h("h3", {class: "sec", text: "The command that will run"}), preview, h("div", {class: "rowline", style: "margin-top:12px"}, h("button", {class: "btn primary", onclick: create, text: "Create table"}), h("button", {class: "btn", onclick: () => copyText(command(), "Command"), text: "Copy command"})), msg,
        h("p", {class: "mute", text: "This is exactly what runs. Nothing is hidden."}))));
  draw();
}

/* tiny highlighter: keywords only, built from text nodes */
const KW = /\b(CREATE|TABLE|INDEX|ON|PRIMARY|KEY|NOT|NULL|UNIQUE|DEFAULT|FOREIGN|REFERENCES|AUTO_INCREMENT|AUTOINCREMENT|SERIAL|make|index|INT|INTEGER|FLOAT|TEXT|TIMESTAMP|DOUBLE|PRECISION|REAL|VARCHAR|NOW|CURRENT_TIMESTAMP)\b/g;
function highlight(text) {
  const f = document.createDocumentFragment(); let last = 0, m; KW.lastIndex = 0;
  while ((m = KW.exec(text))) { if (m.index > last) f.append(text.slice(last, m.index)); f.append(h("span", {class: "kw", text: m[0]})); last = m.index + m[0].length; }
  if (last < text.length) f.append(text.slice(last)); return f;
}

/* ======================= export SQL (forward engineering) ======================= */
function openExport() { return openTab("export", "sql", "Export SQL", "export", buildExport); }
function buildExport(tab) {
  const st = {dialect: "postgres", fk: false, text: ""};
  const code = h("pre", {class: "code", style: "min-height:240px"}), msg = h("div", {class: "msg"});
  const names = {postgres: "PostgreSQL", mysql: "MySQL", sqlite: "SQLite", xdb: "xdb commands"};
  const seg = h("div", {class: "seg"}, Object.keys(names).map(k => h("button", {class: k === st.dialect ? "on" : "", "data-d": k, text: names[k], onclick: () => { st.dialect = k; [...seg.children].forEach(b => b.classList.toggle("on", b.dataset.d === k)); load(); }})));
  const fk = h("input", {type: "checkbox", onchange: e => { st.fk = e.target.checked; load(); }});
  const fmt = h("select", {class: "inp", style: "width:150px", "aria-label": "Format"}, ["sqlite", "mysql", "postgres", "mongo", "csv", "json", "xml"].map(f => h("option", {text: f})));
  async function load() {
    msg.textContent = ""; if (!S.db) { clear(code).textContent = "Open a database first."; return; }
    fk.parentNode.classList.toggle("hidden", st.dialect === "xdb");
    try {
      if (st.dialect === "xdb") { st.text = S.schema ? (await api(dbUrl() + "/diagram")).schema : ""; }
      else st.text = (await api(dbUrl() + "/ddl?dialect=" + st.dialect + "&foreign_keys=" + st.fk)).sql;
      clear(code).appendChild(highlight(st.text || "-- no tables yet"));
    } catch (err) { clear(code).textContent = ""; msg.textContent = err.message; }
  }
  tab.refresh = load; tab.onSchema = load;
  tab.panel.append(h("div", {class: "toolbar"}, h("b", {text: "Forward engineering"}), seg,
    h("label", {class: "chk"}, fk, "Add guessed foreign keys"), h("span", {class: "spacer"}),
    h("button", {class: "btn", onclick: () => copyText(st.text, "SQL")}, ic("copy", "sm"), "Copy"),
    h("button", {class: "btn primary", onclick: () => download((S.db || "database") + "-" + st.dialect + (st.dialect === "xdb" ? ".txt" : ".sql"), new Blob([st.text], {type: "text/plain"}))}, ic("export", "sm"), "Download")),
    h("div", {class: "split2"}, h("div", {}, msg, code),
      h("div", {}, h("h3", {class: "sec", text: "Move the database, rows included"}),
        h("p", {class: "mute", text: "The text on the left is the structure only. To export the data too, pick a format. The file is written to your project's Downloads folder."}),
        h("div", {class: "rowline"}, fmt, h("button", {class: "btn ai", onclick: async () => {
          if (!S.db) return; const f = fmt.value; const d = await consoleCall("export " + S.db + " as " + S.db + "_backup in " + f);
          if (d) { toast(d.output || "Exported."); showOutput(true); } }, text: "Export with data"})),
        h("h3", {class: "sec", text: "Good to know"}),
        h("p", {class: "mute", text: "xdb has no foreign keys. The links are guessed from column names like student_id, so they are optional here. Check them before you run the SQL on a real server."}))));
  load();
}
