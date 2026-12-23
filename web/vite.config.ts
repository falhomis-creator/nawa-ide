import { defineConfig } from 'vite';

// The hub serves the production build at /ide/ (workspace/routes.py). In dev, API calls are proxied to the hub
// with the Origin its LocalGuard expects, so `npm run dev` works against a running hub.
// (This file is run by Vite itself and is not part of the `tsc` type-check: the project has no Node typings.)
const hub = `http://127.0.0.1:${process.env.NAWA_HUB_PORT || 4321}`;

export default defineConfig({
  base: '/ide/',
  esbuild: { jsx: 'automatic' },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2022',
    sourcemap: false,
    chunkSizeWarningLimit: 4500, // Monaco is one large lazy chunk, loaded on first file open
  },
  worker: { format: 'es' },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': { target: hub, changeOrigin: true, ws: true, headers: { origin: hub } } },
  },
});
