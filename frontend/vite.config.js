import { defineConfig } from "vite"; // Vite configuration helper
import react from "@vitejs/plugin-react"; // Official React plugin for JSX + Fast Refresh

export default defineConfig({
  plugins: [react()], // Enable React JSX support
  server: {
    port: 5173, // Local React dev server port
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000", // Forward /api/* requests to FastAPI backend
        changeOrigin: true, // Rewrite Host header cleanly
      },
    },
  },
});
