import { expect, type Page, test } from "@playwright/test";

const password = process.env.DEMO_PASSWORD ?? "";
const files = `${__dirname}/../../evaluation/demo/files`;

async function openCompany(page: Page, name: string) {
  await page.goto("/connexion");
  await page.getByLabel("E-mail").fill("responsable@demo.example");
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByRole("link", { name }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
}

test("a clean invoice goes through both readers and becomes ready", async ({ page }) => {
  test.setTimeout(360_000); // reader A can take over a minute a page without a graphics card
  await openCompany(page, "Comptoir Démo Négoce");
  await page.locator("input[type=file]").setInputFiles(`${files}/comptoir/01.pdf`);
  const row = page.getByRole("row").filter({ hasText: "01.pdf" });
  await expect(row).toContainText("Prête à revoir", { timeout: 330_000 });
  await expect(row).toContainText("Électro Exemple Import");
  await expect(row).toContainText("2\u202f381,000");
  await row.getByRole("link", { name: "01.pdf" }).click();
  await expect(page.getByRole("row", { name: /^Total TTC/ })).toHaveText(/(2\u202f381,000){3}/);
  await expect(page.getByText("Compte probable : 607")).toBeVisible();
  await expect(page.getByRole("row", { name: /^4366/ })).toContainText("380,000");
  await expect(page.getByRole("row", { name: /^401/ })).toContainText("2\u202f381,000");
  await expect(page.getByText("23,800 TND")).toBeVisible();
});

test("a blurred photo is held, and a file of another type is refused", async ({ page }) => {
  await openCompany(page, "Café Démo");
  await page.locator("input[type=file]").setInputFiles(`${files}/cafe/30.jpg`);
  const row = page.getByRole("row").filter({ hasText: "30.jpg" });
  await expect(row).toContainText("À vérifier", { timeout: 30_000 });
  await expect(row).toContainText("Document illisible");
  await page.locator("input[type=file]").setInputFiles({ name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a PDF") });
  await expect(page.getByText("notes.pdf : Format non accepté")).toBeVisible();
});

test("a large file passes through the site whole", async ({ page }) => {
  await openCompany(page, "Démo Services Conseil");
  const start = Buffer.from("%PDF-1.7\n");
  await page.locator("input[type=file]").setInputFiles({ name: "lourd.pdf", mimeType: "application/pdf", buffer: Buffer.concat([start, Buffer.alloc(10 * 1024 * 1024 - start.length, 32)]) });
  await expect(page.getByRole("row").filter({ hasText: "lourd.pdf" })).toContainText("À vérifier", { timeout: 30_000 });
  await page.locator("input[type=file]").setInputFiles({ name: "trop.pdf", mimeType: "application/pdf", buffer: Buffer.concat([start, Buffer.alloc(10 * 1024 * 1024, 32)]) });
  await expect(page.getByText("trop.pdf : Fichier trop lourd")).toBeVisible();
});
