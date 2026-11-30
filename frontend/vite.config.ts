import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwind from '@tailwindcss/vite';

export default defineConfig(({ mode }) => {
  const target = loadEnv(mode, '.', 'VIA4LEGO_').VIA4LEGO_BACKEND ?? 'http://127.0.0.1:8000';
  const proxy = {
    '/api': { target },
    '/ws': { target, ws: true },
  };
  return {
    plugins: [react(), tailwind()],
    server: { host: '127.0.0.1', proxy },
    preview: { host: '127.0.0.1', proxy },
  };
});
