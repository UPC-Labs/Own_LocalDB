import { useEffect, useState } from "react";
import { db } from "./db.js";

const todos = db.table("todos");

export default function App() {
  const [rows, setRows] = useState([]);
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  async function load() {
    try {
      setError("");
      const have = (await db.tables()).tables.map((t) => t.name);
      if (!have.includes("todos"))
        await db.execute("make todos (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT NOT NULL, done INT DEFAULT 0)");
      setRows((await todos.orderBy("id").get()).rows);
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => { load(); }, []);

  async function add(e) {
    e.preventDefault();
    try { await todos.insert({ title: text }); setText(""); await load(); } catch (err) { setError(err.message); }
  }
  async function toggle(r) {
    try { await todos.where("id = ?", [r.id]).update({ done: r.done ? 0 : 1 }); await load(); } catch (err) { setError(err.message); }
  }
  async function remove(r) {
    try { await todos.where("id = ?", [r.id]).remove(); await load(); } catch (err) { setError(err.message); }
  }

  return (
    <main style={{ maxWidth: 520, margin: "40px auto", fontFamily: "system-ui, sans-serif" }}>
      <h1>Todos <small style={{ fontWeight: 400, color: "#667085" }}>React + Own_LocalDB</small></h1>
      <form onSubmit={add} style={{ display: "flex", gap: 8 }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="What needs doing?" required style={{ flex: 1, padding: 8 }} />
        <button>Add</button>
      </form>
      {error && <p style={{ color: "#b42318" }}>{error}</p>}
      <ul style={{ listStyle: "none", padding: 0 }}>
        {rows.map((r) => (
          <li key={r.id} style={{ display: "flex", gap: 8, padding: "8px 0", borderBottom: "1px solid #e2e5eb" }}>
            <input type="checkbox" checked={!!r.done} onChange={() => toggle(r)} />
            <span style={{ flex: 1, textDecoration: r.done ? "line-through" : "none" }}>{r.title}</span>
            <button onClick={() => remove(r)}>Delete</button>
          </li>
        ))}
      </ul>
    </main>
  );
}
