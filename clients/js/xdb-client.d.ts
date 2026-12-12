export class XdbError extends Error { status: number }
export function format(condition: string, params?: unknown[]): string;
export interface Rows<T = Record<string, any>> { rows: T[]; total: number; count: number; columns: string[]; limit: number; offset: number }
export class XdbClient {
  constructor(options?: { url?: string; apiKey?: string; token?: string; database?: string; fetch?: typeof fetch });
  login(username: string, password: string): Promise<{ username: string; role: string }>;
  logout(): void;
  databases(mode?: "sql" | "nosql"): Promise<{ name: string; type: string }[]>;
  createDatabase(name: string): Promise<any>;
  deleteDatabase(name: string): Promise<any>;
  tables(database?: string): Promise<any>;
  execute(command: string, database?: string): Promise<{ output: string; columns?: string[]; rows?: any[] }>;
  table(name: string, database?: string): Table;
}
export class Table {
  where(condition: string, params?: unknown[]): Table;
  orderBy(...cols: string[]): Table;
  select(...cols: string[]): Table;
  limit(n: number): Table;
  offset(n: number): Table;
  get<T = Record<string, any>>(): Promise<Rows<T>>;
  first<T = Record<string, any>>(): Promise<T | null>;
  count(): Promise<number>;
  schema(): Promise<any>;
  search(column: string, text: string, options?: { limit?: number }): Promise<{ results: { score: number; row: Record<string, any> }[]; model: string; searched: number; unindexed: number; changed_since_index: number; approximate: boolean }>;
  semanticIndex(column: string): Promise<{ indexed: number; embedded_now: number; model: string; notice: string }>;
  insert(rowOrRows: object | object[]): Promise<{ message: string }>;
  update(set: object): Promise<{ message: string }>;
  remove(): Promise<{ message: string }>;
}
