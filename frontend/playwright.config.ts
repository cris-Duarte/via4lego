import { defineConfig } from '@playwright/test';

const webkit = process.env.VIA4LEGO_WEBKIT === '1';

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 30_000,
  use: {
    baseURL: 'http://127.0.0.1:4173',
    browserName: webkit ? 'webkit' : 'chromium',
    channel: !webkit && process.env.VIA4LEGO_CHROME === '1' ? 'chrome' : undefined,
    trace: 'retain-on-failure',
    launchOptions: webkit ? {} : { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] },
  },
  webServer: [
    { cwd: '../backend', command: './.venv/bin/python -m tests.e2e_server', url: 'http://127.0.0.1:48101/api/health' },
    {
      command: 'pnpm dev --port 4173 --strictPort', url: 'http://127.0.0.1:4173',
      env: { VIA4LEGO_BACKEND: 'http://127.0.0.1:48101' },
    },
  ],
});
