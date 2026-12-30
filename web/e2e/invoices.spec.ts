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

  // From here on, the keyboard only: open it from the inbox, look at it, approve it.
  await page.goto("/a-revoir");
  const inbox = page.getByRole("row").filter({ hasText: "01.pdf" });
  await expect(inbox).toContainText("Tous les contrôles sont passés.");
  await inbox.getByRole("link").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("img", { name: /^Page 1/ })).toBeVisible();
  await expect(page.getByLabel("Total TTC")).toHaveValue("2\u202f381,000");
  await expect(page.getByText("Compte probable : 607")).toBeVisible();
  await expect(page.getByRole("row", { name: /^4366/ })).toContainText("380,000");
  await expect(page.getByText("23,800 TND")).toBeVisible();
  await page.keyboard.press("c"); // first field: its place on the page lights up
  await expect(page.getByLabel("Matricule du fournisseur")).toBeFocused();
  await expect(page.locator(".mark").first()).toBeVisible();
  await page.keyboard.type("a"); // in a field, a letter is only a letter
  await expect(page.getByRole("button", { name: /^Approuver/ })).toBeDisabled();
  await page.keyboard.press("Backspace");
  await expect(page.getByRole("button", { name: /^Approuver/ })).toBeEnabled();
  await page.keyboard.press("Escape");
  await page.keyboard.press("a"); // only moves to the button
  await expect(page.getByRole("button", { name: /^Approuver/ })).toBeFocused();
  await expect(page.getByText("Écriture proposée")).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Écriture comptabilisée")).toBeVisible();
  await expect(page.getByText(/^Approuvée par Responsable Démo/)).toBeVisible();
  await expect(page.getByRole("link", { name: /^(Facture suivante|Retour à la liste)/ })).toBeFocused();
  await page.goto("/");
  await expect(page.getByRole("row").filter({ hasText: "Comptoir Démo Négoce" }).getByRole("cell").nth(5)).toHaveText("1");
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

test("an unreadable photo is typed by hand, refused while wrong, then rejected and taken back", async ({ page }) => {
  await openCompany(page, "Café Démo"); // 30.jpg was sent by the test above
  await page.getByRole("link", { name: "30.jpg" }).click();
  await expect(page.getByRole("img", { name: /^Page 1/ })).toBeVisible();
  await expect(page.getByLabel("Total TTC")).toHaveValue("");
  await expect(page.getByRole("button", { name: /^Approuver/ })).toHaveCount(0);
  await page.getByLabel("Matricule du fournisseur").fill("0000115RAM000");
  await page.getByLabel("Matricule du client").fill("0000003CAM000");
  await page.getByLabel("Numéro").fill("ESSAI 1");
  await page.getByLabel("Date").fill("31/02/2027");
  await page.getByLabel("TVA %").selectOption("19");
  await page.getByLabel("Montant HT").fill("100,000");
  await page.getByLabel("TVA", { exact: true }).fill("19,000");
  await page.getByLabel("Droit de timbre").fill("1,000");
  await page.getByLabel("Total TTC").fill("120");
  await page.getByLabel("Compte de charge").selectOption("601");
  await page.keyboard.press("Tab");
  await page.getByLabel("Total TTC").press("Enter");
  await expect(page.getByText(/date qui existe/)).toBeVisible();
  await page.getByLabel("Date").fill("5/1/2027");
  await page.getByLabel("Total TTC").press("Enter");
  await expect(page.getByText(/trois décimales/)).toBeVisible();
  await page.getByLabel("Total TTC").fill("121,000");
  await page.getByLabel("Total TTC").press("Enter");
  await expect(page.getByText("Le total ne correspond pas")).toBeVisible();
  await page.getByLabel("Total TTC").fill("120,000");
  await page.getByLabel("Total TTC").press("Enter");
  await expect(page.getByText("Écriture proposée")).toBeVisible();
  await expect(page.getByText(/05\/01\/2027 · 120,000 TND/)).toBeVisible();
  await expect(page.getByText(/^Valeurs vérifiées par Responsable Démo/)).toBeVisible();
  await expect(page.getByRole("row", { name: /^401/ })).toContainText("120,000");
  await page.keyboard.press("r");
  await expect(page.getByLabel("Raison du rejet")).toBeFocused();
  await page.getByLabel("Raison du rejet").selectOption("unreadable");
  await page.getByLabel("Précision").press("Enter");
  await expect(page.getByText("Raison : Illisible")).toBeVisible();
  await page.getByRole("button", { name: "Annuler le rejet" }).click();
  await expect(page.getByText("Rejet annulé par une personne.")).toBeVisible();
});
