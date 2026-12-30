import { defineConfig } from "@playwright/test";

// The whole demo, on the application already started and prepared on this computer. See DEMO.md.
export default defineConfig({
  testDir: "rehearsal",
  workers: 1,
  // DEMO_RECORD=1 also writes a video, with captions, in test-results/
  use: { baseURL: process.env.WEB_URL ?? "http://localhost:3000", locale: "fr-FR", viewport: { width: 1440, height: 900 }, video: process.env.DEMO_RECORD ? { mode: "on", size: { width: 1440, height: 900 } } : "off" },
});
