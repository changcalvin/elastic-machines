import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // The dev server signs dashboard calls with ADMIN_TOKEN from backend/.env, so the browser never holds it.
  // ponytail: dev server only, and anyone who can open it sees admin data. A shared deployment needs sign-in.
  const token = loadEnv(mode, fileURLToPath(new URL("../backend", import.meta.url)), "").ADMIN_TOKEN;
  if (!token) throw new Error("Set ADMIN_TOKEN in backend/.env");

  return {
    plugins: [react()],
    server: { proxy: { "/admin": { target: "http://127.0.0.1:8000", headers: { "x-api-key": token } } } },
  };
});
