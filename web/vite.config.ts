import path from "node:path";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, path.resolve(__dirname, ".."), "");
  const apiPort = env.AEO_API_PORT || "8100";
  const apiOrigin = `http://127.0.0.1:${apiPort}`;
  const vitePort = Number(env.AEO_VITE_PORT || "5180");

  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: vitePort,
      strictPort: true,
      proxy: {
        "/api": {
          target: apiOrigin,
          // Dev parity with the web container: inject the API key server-side
          headers: env.AEO_API_KEY ? { "X-API-Key": env.AEO_API_KEY } : undefined,
        },
        "/health": apiOrigin,
      },
    },
  };
});
