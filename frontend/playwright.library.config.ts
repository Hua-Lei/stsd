import { defineConfig } from '@playwright/test'
import base from './playwright.config'

const baseURL = 'http://127.0.0.1:5181'
export default defineConfig({
  ...base,
  testMatch: 'backend-library.spec.ts',
  testIgnore: [],
  use: { ...base.use, baseURL },
  webServer: {
    command: 'npm run dev -- --host 127.0.0.1 --port 5181 --strictPort --bypass-lock',
    url: baseURL,
    reuseExistingServer: false,
  },
})
