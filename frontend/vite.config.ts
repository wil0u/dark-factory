import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Built into the Python package: FastAPI serves it from src/dark_factory/static.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: '../src/dark_factory/static', emptyOutDir: true },
});
