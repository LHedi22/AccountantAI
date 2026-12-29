import { defineConfig } from "@playwright/test";

// Runs against the application already started on localhost (see README).
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  use: { baseURL: process.env.WEB_URL ?? "http://localhost:3000", locale: "fr-FR" },
});
