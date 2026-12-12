import { XdbClient } from "../../../xdb-client.js";   // when you copy this into your own project: copy xdb-client.js into src/ and import "./xdb-client.js"

export const db = new XdbClient({
  url: import.meta.env.VITE_XDB_URL,
  apiKey: import.meta.env.VITE_XDB_KEY,
  database: import.meta.env.VITE_XDB_DB,
});
