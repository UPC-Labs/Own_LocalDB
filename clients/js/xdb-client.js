/**
 * xdb-client.js - use Own_LocalDB from React, Vue, plain JavaScript or Node 18+. No dependencies.
 *
 *   import { XdbClient } from "./xdb-client.js";
 *   const db = new XdbClient({ url: "http://127.0.0.1:8000", apiKey: "xdb_...", database: "shop" });
 *   const { rows } = await db.table("users").where("city = ?", ["Chennai"]).orderBy("-id").limit(10).get();
 *   await db.table("users").insert({ name: "Anu", city: "Madurai" });
 *   await db.table("users").where("id = ?", [1]).update({ city: "Salem" });
 *   await db.table("users").where("id = ?", [1]).remove();
 *
 * Use  apiKey  (a project key, see README "Project keys")  OR  await db.login(username, password).
 * Values passed in the [ ] list are escaped for you, so text like  O'Brien  or  x'; exclude users  is safe.
 */

export class XdbError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "XdbError";
    this.status = status;           // HTTP status, or 0 when the server could not be reached
  }
}

/** Replaces each ? (outside quotes) with an escaped value. */
export function format(condition, params = []) {
  let out = "", used = 0, quoted = false;
  for (const ch of String(condition)) {
    if (ch === "'") quoted = !quoted;
    if (ch === "?" && !quoted) {
      if (used >= params.length) throw new XdbError("Not enough values for the ? placeholders.", 0);
      out += literal(params[used++]);
    } else out += ch;
  }
  if (used !== params.length) throw new XdbError("More values than ? placeholders.", 0);
  return out;
}

function literal(v) {
  if (v === null || v === undefined) return "null";
  if (typeof v === "number") {
    if (!Number.isFinite(v)) throw new XdbError("Numbers must be finite.", 0);
    return String(v);
  }
  if (typeof v === "boolean") return v ? "1" : "0";
  if (typeof v === "string") return "'" + v.replaceAll("'", "''") + "'";
  throw new XdbError("Only text, numbers, booleans and null can be used as values.", 0);
}

export class XdbClient {
  /** @param {{url?: string, apiKey?: string, token?: string, database?: string, fetch?: Function}} options */
  constructor({ url = "http://127.0.0.1:8000", apiKey = null, token = null, database = null, fetch: f = null } = {}) {
    this.url = url.replace(/\/+$/, "");
    this.apiKey = apiKey;
    this.token = token;
    this.database_ = database;
    this._fetch = f || ((...a) => globalThis.fetch(...a));
  }

  async login(username, password) {
    const d = await this.request("POST", "/login", { body: { username, password }, auth: false });
    this.token = d.token;
    return { username: d.username, role: d.role };
  }

  logout() { this.token = null; }

  async request(method, path, { query, body, auth = true } = {}) {
    const headers = { "Content-Type": "application/json" };
    if (auth) {
      if (this.apiKey) headers["X-API-Key"] = this.apiKey;
      else if (this.token) headers["Authorization"] = "Bearer " + this.token;
    }
    let url = this.url + path;
    if (query) {
      const q = new URLSearchParams();
      for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
      const s = q.toString();
      if (s) url += "?" + s;
    }
    let res;
    try {
      res = await this._fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      throw new XdbError(`Could not reach the database server at ${this.url}. Is "python main.py" running?`, 0);
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty or not JSON */ }
    if (!res.ok) {
      const d = data && data.detail;
      throw new XdbError(typeof d === "string" ? d : `Request failed (${res.status})`, res.status);
    }
    return data;
  }

  _db(name) {
    const n = name || this.database_;
    if (!n) throw new XdbError("No database chosen. Pass { database: \"name\" } to XdbClient or to the call.", 0);
    return encodeURIComponent(n);
  }

  databases(mode) { return this.request("GET", "/api/databases", { query: { mode } }); }
  createDatabase(name) { return this.request("POST", "/api/databases", { body: { name } }); }
  deleteDatabase(name) { return this.request("DELETE", "/api/databases/" + encodeURIComponent(name)); }
  async tables(database) { return this.request("GET", `/api/db/${this._db(database)}/tables`); }

  /** Run any data command, e.g. "make notes (id INT PRIMARY KEY, text TEXT)". A single SELECT also returns rows. */
  async execute(command, database) {
    return this.request("POST", `/api/db/${this._db(database)}/execute`, { body: { command } });
  }

  table(name, database) { return new Table(this, name, database || this.database_); }
}

export class Table {
  constructor(client, name, database, state = {}) {
    this.client = client; this.name = name; this.database = database; this.state = state;
  }

  _with(patch) { return new Table(this.client, this.name, this.database, { ...this.state, ...patch }); }
  _path() { return `/api/db/${this.client._db(this.database)}/tables/${encodeURIComponent(this.name)}`; }

  /** where("age > ? and city = ?", [18, "Chennai"]). Several where() calls are combined with AND. */
  where(condition, params = []) {
    const part = "(" + format(condition, params) + ")";
    return this._with({ where: this.state.where ? this.state.where + " and " + part : part });
  }
  /** orderBy("-age", "name")  -> age descending, then name */
  orderBy(...cols) { return this._with({ order: cols.join(",") }); }
  select(...cols) { return this._with({ columns: cols.join(",") }); }
  limit(n) { return this._with({ limit: n }); }
  offset(n) { return this._with({ offset: n }); }

  /** @returns {Promise<{rows: object[], total: number, count: number, columns: string[]}>} */
  async get() {
    const { where, order, columns, limit, offset } = this.state;
    return this.client.request("GET", this._path() + "/rows", { query: { where, order, columns, limit, offset } });
  }
  async first() { const d = await this.limit(1).get(); return d.rows[0] || null; }
  async count() { const d = await this.limit(1).get(); return d.total; }
  async schema() { return this.client.request("GET", this._path()); }

  /**
   * Find rows by similarity of a text column (index it first with semanticIndex).
   * @returns {Promise<{results: {score: number, row: object}[], model: string, unindexed: number, changed_since_index: number}>}
   */
  async search(column, text, { limit = 5 } = {}) {
    return this.client.request("GET", this._path() + "/search", { query: { column, q: text, limit } });
  }
  /** Build or refresh the search index of a text column. Run again after adding rows. Needs write access. */
  async semanticIndex(column) {
    return this.client.request("POST", this._path() + "/semantic-index", { body: { column } });
  }

  /** insert({name: "Anu"}) or insert([{...}, {...}]) */
  async insert(rowOrRows) {
    const body = Array.isArray(rowOrRows) ? { rows: rowOrRows } : { values: rowOrRows };
    return this.client.request("POST", this._path() + "/rows", { body });
  }
  /** Needs where() first. */
  async update(set) {
    this._needWhere("update");
    return this.client.request("PATCH", this._path() + "/rows", { query: { where: this.state.where }, body: { set } });
  }
  /** Needs where() first. To empty a whole table use execute("exclude from table"). */
  async remove() {
    this._needWhere("remove");
    return this.client.request("DELETE", this._path() + "/rows", { query: { where: this.state.where } });
  }
  _needWhere(what) {
    if (!this.state.where) throw new XdbError(`${what}() needs a where() condition first, so nothing is changed by accident.`, 0);
  }
}
