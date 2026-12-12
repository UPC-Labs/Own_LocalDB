// Run by tests/clients/test_js_client.py against a real server:  node clients/js/test/client.test.mjs
// Needs XDB_URL, XDB_USER, XDB_PASS in the environment (a user that already exists).
import assert from "node:assert/strict";
import { XdbClient, XdbError, format } from "../xdb-client.js";

const url = process.env.XDB_URL, user = process.env.XDB_USER, pass = process.env.XDB_PASS;
let passed = 0;
async function t(name, fn) { await fn(); passed++; console.log("ok -", name); }
const rejects = async (p, status, text) => {
  try { await p; } catch (e) {
    assert.ok(e instanceof XdbError, "expected XdbError, got " + e);
    assert.equal(e.status, status);
    if (text) assert.match(e.message, text);
    return;
  }
  assert.fail("expected an error");
};

// ---- format() is pure ----
await t("format escapes values", () => {
  assert.equal(format("a = ? and b = ?", ["O'Brien", 5]), "a = 'O''Brien' and b = 5");
  assert.equal(format("a = ?", ["x'; exclude users; --"]), "a = 'x''; exclude users; --'");
  assert.equal(format("a is ?", [null]), "a is null");
  assert.equal(format("done = ?", [true]), "done = 1");
  assert.equal(format("name = 'why?' and id = ?", [3]), "name = 'why?' and id = 3");
  assert.throws(() => format("a = ?", []), XdbError);
  assert.throws(() => format("a = ?", [1, 2]), XdbError);
  assert.throws(() => format("a = ?", [{}]), XdbError);
  assert.throws(() => format("a = ?", [NaN]), XdbError);
});

// ---- login mode ----
const c = new XdbClient({ url });
await t("login and create a database", async () => {
  await rejects(c.databases(), 401);
  const who = await c.login(user, pass);
  assert.equal(who.username, user);
  await c.createDatabase("jsdemo");
  const list = await c.databases();
  assert.ok(list.some(d => d.name === "jsdemo"));
  await rejects(c.createDatabase("jsdemo"), 409);
  await rejects(new XdbClient({ url }).login(user, "wrong-password"), 401);
});

await t("execute makes a table and select returns rows", async () => {
  await c.execute("make users (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, city TEXT, age INT)", "jsdemo");
  const r = await c.execute("select * from users", "jsdemo");
  assert.deepEqual(r.columns, ["id", "name", "city", "age"]);
  await rejects(c.execute("selekt", "jsdemo"), 400);
  await rejects(c.execute("begin", "jsdemo"), 400);
});

const users = c.table("users", "jsdemo");
await t("insert one and many", async () => {
  await users.insert({ name: "Ram", city: "Chennai", age: 20 });
  await users.insert([{ name: "Mani", city: "Madurai", age: 17 }, { name: "O'Brien", city: null, age: 40 }, { name: "Anu", city: "Chennai", age: 31 }]);
  const d = await users.get();
  assert.equal(d.total, 4);
  assert.equal(d.rows[2].name, "O'Brien");
  assert.equal(d.rows[2].city, null);
});

await t("where, orderBy, select, limit, offset, first, count", async () => {
  const d = await users.where("city = ?", ["Chennai"]).orderBy("-age").get();
  assert.deepEqual(d.rows.map(r => r.name), ["Anu", "Ram"]);
  assert.equal((await users.where("age > ?", [18]).where("city = ?", ["Chennai"]).get()).total, 2);   // AND-combined
  assert.deepEqual((await users.select("name").orderBy("name").limit(2).get()).rows, [{ name: "Anu" }, { name: "Mani" }]);
  assert.equal((await users.orderBy("id").limit(2).offset(3).get()).count, 1);
  assert.equal((await users.where("name = ?", ["O'Brien"]).first()).age, 40);
  assert.equal(await users.where("name = ?", ["nobody"]).first(), null);
  assert.equal(await users.where("age < ?", [30]).count(), 2);
  const evil = await users.where("name = ?", ["x' or '1'='1"]).get();
  assert.equal(evil.total, 0);
});

await t("update and remove need where, and change only what matches", async () => {
  await rejects(users.update({ age: 1 }), 0, /where/);
  await rejects(users.remove(), 0, /where/);
  await users.where("name = ?", ["Ram"]).update({ city: "Salem", age: 21 });
  assert.equal((await users.where("name = ?", ["Ram"]).first()).city, "Salem");
  await users.where("age > ?", [35]).remove();
  assert.equal((await users.get()).total, 3);
  await rejects(users.insert({ age: 5 }), 400);          // NOT NULL name
  await rejects(users.where("nam = ?", ["x"]).get(), 400, /does not exist/);
});

await t("schema and tables", async () => {
  const s = await users.schema();
  assert.equal(s.columns[0].name, "id");
  const all = await c.tables("jsdemo");
  assert.equal(all.tables[0].name, "users");
  await rejects(c.table("nope", "jsdemo").get(), 404);
});

await t("clear errors for missing database and unreachable server", async () => {
  await rejects(new XdbClient({ url }).table("users").get(), 0, /No database chosen/);
  await rejects(new XdbClient({ url: "http://127.0.0.1:1", token: "x" }).databases(), 0, /Could not reach/);
});

await t("semantic search (index, search, stale rows)", async () => {
  await c.execute("make places (id INT PRIMARY KEY AUTO_INCREMENT, about TEXT)", "jsdemo");
  const places = c.table("places", "jsdemo");
  await places.insert([{ about: "long sandy beach on the Chennai coast" }, { about: "historic temple in Madurai" }]);
  await rejects(places.search("about", "beach"), 400, /not indexed/);
  const r = await places.semanticIndex("about");
  assert.equal(r.indexed, 2);
  const s = await places.search("about", "chenai beech", { limit: 1 });
  assert.equal(s.results.length, 1);
  assert.match(s.results[0].row.about, /beach/);
  assert.ok(s.results[0].score > 0);
  await places.insert({ about: "new fish market" });
  assert.equal((await places.search("about", "fish")).unindexed, 1);
  await rejects(places.search("nope", "x"), 400);
});

// ---- project key mode ----
const keyRes = await fetch(url + "/api/keys", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + c.token },
  body: JSON.stringify({ name: "js test", database: "jsdemo", access: "write" }) });
const writeKey = (await keyRes.json()).key;
const readRes = await fetch(url + "/api/keys", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + c.token },
  body: JSON.stringify({ name: "js read", database: "jsdemo", access: "read" }) });
const readKey = (await readRes.json()).key;

await t("project key: works without login, limited to its database", async () => {
  const app = new XdbClient({ url, apiKey: writeKey, database: "jsdemo" });
  await app.table("users").insert({ name: "KeyUser" });
  assert.equal((await app.table("users").where("name = ?", ["KeyUser"]).get()).total, 1);
  assert.deepEqual((await app.databases()).map(d => d.name), ["jsdemo"]);
  await rejects(app.createDatabase("other"), 403);
  await rejects(app.table("users", "someother").get(), 403);
});

await t("keys: write key may index, read key may search but not index", async () => {
  const w = new XdbClient({ url, apiKey: writeKey, database: "jsdemo" });
  await w.table("places").semanticIndex("about");
  const r = new XdbClient({ url, apiKey: readKey, database: "jsdemo" });
  assert.ok((await r.table("places").search("about", "temple")).results.length > 0);
  await rejects(r.table("places").semanticIndex("about"), 403);
});

await t("read-only key cannot change data", async () => {
  const app = new XdbClient({ url, apiKey: readKey, database: "jsdemo" });
  assert.ok((await app.table("users").get()).total >= 4);
  await rejects(app.table("users").insert({ name: "x" }), 403);
  await rejects(app.table("users").where("id = ?", [1]).remove(), 403);
  await rejects(app.execute("exclude users"), 403);
});

await t("bad key", async () => {
  await rejects(new XdbClient({ url, apiKey: "xdb_wrongwrongwrongwrongwrong", database: "jsdemo" }).table("users").get(), 401);
});

console.log(`\n${passed} groups passed`);
