import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const api = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/health": api,
      "/tasks": api,
      "/memory": api,
      "/escalations": api,
      "/desk": api,
    },
  },
});
