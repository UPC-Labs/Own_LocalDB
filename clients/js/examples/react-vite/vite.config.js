import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({ plugins: [react()], server: { port: 5173 } });   // 5173 is allowed by the database server's CORS list
