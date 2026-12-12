"use strict";
/* Own_LocalDB workbench - ER diagram (reverse engineering). Tables are drawn from the live database; links are GUESSES from column names. */
const BW = 232, RH = 22, HH = 34;
function openDiagram(focus) { const t = openTab("diagram", "er", "ER diagram", "diagram", buildDiagram); if (focus && t.select) t.select(focus); return t; }

function buildDiagram(tab) {
  const st = tab.st = {pos: {}, sel: null, zoom: 1, compact: false};
  const box = h("div", {class: "dgbox"}), zoomLbl = h("span", {class: "zoomv", text: "100%"});
  const boxH = t => st.compact ? HH + 6 : HH + Math.max(1, t.columns.length) * RH + 8;
  const rowY = (t, col) => { const i = t.columns.findIndex(c => c.name === col); return st.compact || i < 0 ? HH / 2 : HH + 4 + i * RH + RH / 2; };

  function autoPos(tables) {
    const per = Math.max(1, Math.ceil(Math.sqrt(tables.length * 1.4))), pos = {}; let x = 30, y = 30, rowMax = 0;
    tables.forEach((t, i) => { if (i && i % per === 0) { x = 30; y += rowMax + 70; rowMax = 0; } pos[t.name] = {x, y}; x += BW + 110; rowMax = Math.max(rowMax, boxH(t)); });
    return pos;
  }
  function layout() {
    const d = S.schema; if (!d) return;
    let saved = {}; try { saved = JSON.parse(store("xdb_layout_" + S.db) || "{}"); } catch (e) {}
    st.pos = autoPos(d.tables);
    const kept = Object.keys(saved).filter(k => st.pos[k] && saved[k] && typeof saved[k].x === "number" && typeof saved[k].y === "number");
    kept.forEach(k => { st.pos[k] = saved[k]; });
    if (kept.length) {                       // tables added after the layout was saved go in a fresh row underneath
      let bottom = 0; d.tables.filter(t => kept.includes(t.name)).forEach(t => { bottom = Math.max(bottom, st.pos[t.name].y + boxH(t)); });
      d.tables.filter(t => !kept.includes(t.name)).forEach((t, i) => { st.pos[t.name] = {x: 30 + i * (BW + 110), y: bottom + 60}; });
    }
  }
  function draw() {
    clear(box); const d = S.schema;
    if (!d || !d.tables.length) {
      box.appendChild(h("div", {class: "emptyv", style: "height:100%"}, h("h3", {text: "No tables to draw yet"}), h("div", {text: "Design a table, import a file, or ask the AI to design a database. It appears here."}),
        h("div", {class: "rowline"}, h("button", {class: "btn primary", onclick: () => openDesigner(), text: "Design a table"}), h("button", {class: "btn ai", onclick: () => aiPrefill("do", "design "), text: "Design with AI"})))); return;
    }
    const geo = {}; let W = 600, H = 400;
    d.tables.forEach(t => { const p = st.pos[t.name]; geo[t.name] = {x: p.x, y: p.y, h: boxH(t), t}; W = Math.max(W, p.x + BW + 60); H = Math.max(H, p.y + boxH(t) + 60); });
    const z = st.zoom, svg = sv("svg", {width: W * z, height: H * z, viewBox: `0 0 ${W} ${H}`, id: "dgSvgEl", role: "img", "aria-label": "ER diagram of " + S.db});
    svg.appendChild(sv("rect", {x: 0, y: 0, width: W, height: H, style: "fill:var(--bg)"}));
    const ff = "Segoe UI,system-ui,sans-serif", mono = "Cascadia Code,Consolas,monospace";
    // links first, so boxes sit on top. Each link starts at the linking column's row and ends at the key row it points to.
    d.relations.forEach(r => {
      const a = geo[r.from_table], b = geo[r.to_table]; if (!a || !b) return;
      const ay = a.y + rowY(a.t, r.from_column), by = b.y + rowY(b.t, r.to_column);
      let x1, x2, dir;
      if (a.x + BW + 30 <= b.x) { x1 = a.x + BW; x2 = b.x; dir = 1; } else if (b.x + BW + 30 <= a.x) { x1 = a.x; x2 = b.x + BW; dir = -1; } else { x1 = a.x + BW; x2 = b.x + BW; dir = 2; }
      const k = dir === 2 ? 60 : Math.max(40, Math.abs(x2 - x1) / 2), c1 = dir === 2 ? x1 + k : x1 + dir * k, c2 = dir === 2 ? x2 + k : x2 - dir * k;
      const on = st.sel && (r.from_table === st.sel || r.to_table === st.sel), dim = st.sel && !on;
      const p = sv("path", {d: `M${x1},${ay} C${c1},${ay} ${c2},${by} ${x2},${by}`, fill: "none", style: "stroke:" + (on ? "var(--ai)" : "var(--accent)") + ";opacity:" + (dim ? .22 : .9), "stroke-width": on ? 2.4 : 1.6, "stroke-dasharray": "6 4"});
      p.appendChild(sv("title", {}, r.from_table + "." + r.from_column + " → " + r.to_table + "." + r.to_column + " (guessed from the name)"));
      svg.appendChild(p);
      const lab = (x, y, t) => svg.appendChild(sv("text", {x, y: y - 5, "text-anchor": "middle", "font-size": "11", "font-weight": "700", style: "fill:" + (on ? "var(--ai)" : "var(--accent)") + ";opacity:" + (dim ? .3 : 1), "font-family": ff}, t));
      lab(x1 + (dir === -1 ? -11 : 11), ay, r.kind === "one-to-one" ? "1" : "N"); lab(x2 + (dir === 1 ? -11 : 11), by, "1");
    });
    const fkOf = t => new Set(d.relations.filter(r => r.from_table === t.name).map(r => r.from_column));
    d.tables.forEach(t => {
      const g = geo[t.name], sel = st.sel === t.name, related = st.sel && d.relations.some(r => (r.from_table === st.sel && r.to_table === t.name) || (r.to_table === st.sel && r.from_table === t.name));
      const grp = sv("g", {transform: `translate(${g.x},${g.y})`, style: "cursor:grab", opacity: st.sel && !sel && !related ? .45 : 1, tabindex: "0", role: "button", "aria-label": "Table " + t.name}); grp.dataset.name = t.name;
      grp.appendChild(sv("rect", {x: 3, y: 4, width: BW, height: g.h, rx: 9, style: "fill:#000;opacity:.18"}));
      grp.appendChild(sv("rect", {width: BW, height: g.h, rx: 9, style: "fill:var(--s1);stroke:" + (sel ? "var(--ai)" : "var(--line2)"), "stroke-width": sel ? 2.4 : 1.2}));
      grp.appendChild(sv("path", {d: `M0,${HH} L0,9 Q0,0 9,0 L${BW - 9},0 Q${BW},0 ${BW},9 L${BW},${HH} Z`, style: "fill:" + tint(t.name)}));
      grp.appendChild(sv("text", {x: 12, y: 22, "font-size": "13.5", "font-weight": "700", fill: "#fff", "font-family": ff}, short(t.name, 22)));
      grp.appendChild(sv("text", {x: BW - 10, y: 22, "text-anchor": "end", "font-size": "11", fill: "#fff", "fill-opacity": ".85", "font-family": ff}, t.rows.toLocaleString() + " rows"));
      if (!st.compact) {
        const fk = fkOf(t);
        t.columns.forEach((c, i) => {
          const y = HH + 4 + i * RH + 15;
          if (i % 2) grp.appendChild(sv("rect", {x: 1, y: HH + 4 + i * RH, width: BW - 2, height: RH, style: "fill:var(--s2)"}));
          const tag = c.pk ? "PK" : (fk.has(c.name) ? "FK" : "");
          if (tag) grp.appendChild(sv("text", {x: 11, y, "font-size": "10", "font-weight": "700", "font-family": mono, style: "fill:" + (c.pk ? "var(--ai)" : "var(--accent)")}, tag));
          grp.appendChild(sv("text", {x: 34, y, "font-size": "12.5", "font-family": ff, "font-weight": c.pk ? "700" : "400", style: "fill:var(--ink)"}, short(c.name, 19)));
          grp.appendChild(sv("text", {x: BW - 10, y, "text-anchor": "end", "font-size": "11", "font-family": mono, style: "fill:var(--faint)"}, c.type + (c.not_null && !c.pk ? " !" : "") + (c.unique && !c.pk ? " u" : "")));
        });
      }
      grp.addEventListener("pointerdown", e => startDrag(e, t.name));
      grp.addEventListener("dblclick", () => openTable(t.name));
      grp.addEventListener("keydown", e => { if (e.key === "Enter") openTable(t.name); });
      svg.appendChild(grp);
    });
    box.appendChild(svg); box.appendChild(h("div", {class: "dghint", text: "Drag to arrange · click to highlight · double-click to open the table"}));
    zoomLbl.textContent = Math.round(z * 100) + "%";
  }
  function startDrag(e, name) {
    e.preventDefault(); const p0 = st.pos[name]; let moved = false;
    const at = ev => { const r = box.getBoundingClientRect(); return {x: (ev.clientX - r.left + box.scrollLeft) / st.zoom, y: (ev.clientY - r.top + box.scrollTop) / st.zoom}; };
    const s0 = at(e), ox = s0.x - p0.x, oy = s0.y - p0.y;
    const move = ev => { const a = at(ev); const np = {x: Math.max(0, Math.round(a.x - ox)), y: Math.max(0, Math.round(a.y - oy))}; if (Math.abs(np.x - p0.x) + Math.abs(np.y - p0.y) > 3) moved = true; st.pos[name] = np; draw(); };
    const up = () => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", up);
      if (moved) store("xdb_layout_" + S.db, JSON.stringify(st.pos)); else { st.sel = st.sel === name ? null : name; draw(); }
    };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  }
  function svgText() {
    const el = box.querySelector("svg"), vb = el.getAttribute("viewBox").split(" "), c = el.cloneNode(true);
    c.setAttribute("width", vb[2]); c.setAttribute("height", vb[3]); c.setAttribute("xmlns", SVGNS);
    let t = new XMLSerializer().serializeToString(c); const cs = getComputedStyle(document.documentElement);
    t = t.replace(/var\((--[\w-]+)\)/g, (m, v) => cs.getPropertyValue(v).trim() || "#000");
    return t;
  }
  const zoom = z => { st.zoom = Math.max(.3, Math.min(2, z)); draw(); };
  function fit() { const el = box.querySelector("svg"); if (!el) return; const vb = el.getAttribute("viewBox").split(" "); st.zoom = Math.max(.3, Math.min(1, (box.clientWidth - 20) / vb[2], (box.clientHeight - 20) / vb[3])); draw(); }
  tab.select = name => { st.sel = name; draw(); };
  tab.refresh = tab.onSchema = () => { layout(); draw(); };
  tab.onShow = () => { if (!st.ready) { st.ready = true; layout(); draw(); setTimeout(() => { if (S.schema && S.schema.tables.length > 6) fit(); }, 0); } };
  box.addEventListener("wheel", e => { if (e.ctrlKey) { e.preventDefault(); zoom(st.zoom + (e.deltaY < 0 ? .1 : -.1)); } }, {passive: false});
  const exportMenu = e => { const r = e.currentTarget.getBoundingClientRect(); menu(r.left, r.bottom + 4, [
    {label: "Download PNG", icon: "export", run: () => {
      const el = box.querySelector("svg"); if (!el) return; const vb = el.getAttribute("viewBox").split(" "), w = +vb[2], hh = +vb[3], img = new Image();
      img.onload = () => { const c = h("canvas"); c.width = w * 2; c.height = hh * 2; const x = c.getContext("2d"); x.scale(2, 2); x.drawImage(img, 0, 0); c.toBlob(b => download((S.db || "database") + "-diagram.png", b), "image/png"); };
      img.src = "data:image/svg+xml;charset=utf-8," + enc(svgText()); }},
    {label: "Download SVG", icon: "export", run: () => { if (box.querySelector("svg")) download((S.db || "database") + "-diagram.svg", new Blob([svgText()], {type: "image/svg+xml"})); }},
    {label: "Copy as Mermaid text", icon: "copy", run: () => S.schema && copyText(S.schema.mermaid, "Mermaid diagram text")},
    {label: "Copy schema commands", icon: "copy", run: () => S.schema && copyText(S.schema.schema, "Schema commands")}, "-",
    {label: "Export SQL…", icon: "export", run: () => openExport()}]); };
  tab.panel.append(h("div", {class: "toolbar"}, h("b", {text: "ER diagram"}), h("span", {class: "mute", text: "Reverse-engineered from " + (S.db || "the database") + ". Dashed links are guessed from column names."}), h("span", {class: "spacer"}),
    h("button", {class: "btn sm", onclick: () => loadSchema(), title: "Read the database again"}, ic("refresh", "sm"), "Reload"),
    h("button", {class: "btn sm", onclick: () => { store("xdb_layout_" + S.db, "{}"); layout(); draw(); }, title: "Arrange the tables again"}, ic("arrange", "sm"), "Auto-arrange"),
    h("label", {class: "chk"}, h("input", {type: "checkbox", onchange: e => { st.compact = e.target.checked; layout(); draw(); }}), "Names only"),
    h("button", {class: "btn sm icon", "aria-label": "Zoom out", onclick: () => zoom(st.zoom - .1)}, ic("minus", "sm")), zoomLbl,
    h("button", {class: "btn sm icon", "aria-label": "Zoom in", onclick: () => zoom(st.zoom + .1)}, ic("plus", "sm")),
    h("button", {class: "btn sm icon", "aria-label": "Fit to window", title: "Fit to window", onclick: fit}, ic("fit", "sm")),
    h("button", {class: "btn sm primary", onclick: exportMenu}, ic("export", "sm"), "Export")), box);
}
