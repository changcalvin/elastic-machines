import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // The dev server signs dashboard calls with ADMIN_TOKEN from backend/.env, so the browser never holds it.
  // ponytail: dev server only, and anyone who can open it sees admin data. A shared deployment needs sign-in.
  // In Docker, compose passes both through the environment instead.
  const env = loadEnv(mode, fileURLToPath(new URL("../backend", import.meta.url)), "");
  const token = process.env.ADMIN_TOKEN || env.ADMIN_TOKEN;
  if (!token) throw new Error("Set ADMIN_TOKEN in backend/.env");
  const target = process.env.GATEWAY_URL || "http://127.0.0.1:8000";

  return {
    plugins: [react()],
    server: { proxy: { "/admin": { target, headers: { "x-api-key": token } } } },
  };
});
