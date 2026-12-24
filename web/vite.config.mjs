import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    proxy: { "/v1": "http://127.0.0.1:18764", "/docs": "http://127.0.0.1:18764" },
  },
});
