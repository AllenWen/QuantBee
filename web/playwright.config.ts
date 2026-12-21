import { defineConfig } from '@playwright/test';

// Run against the actual static export, not Next's development server.
const baseURL = 'http://127.0.0.1:4173';
export default defineConfig({
  testDir: './tests',
  outputDir: './.next/playwright-results',
  webServer: { command: 'npm run preview', url: baseURL, reuseExistingServer: true },
  use: { baseURL, locale: 'zh-CN' },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
});
