import { readFileSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";

const password = process.env.DEMO_PASSWORD ?? "";

async function openDecember(page: Page) {
  await page.goto("/connexion");
  await page.getByLabel("E-mail").fill("responsable@demo.example");
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByRole("link", { name: "Comptoir Démo Négoce" }).click();
  await page.getByRole("link", { name: "Fin de mois" }).click();
  await page.getByRole("link", { name: "décembre 2026" }).click();
  await expect(page.getByRole("heading", { name: /^Vérification finale, décembre 2026/ })).toBeVisible();
}

/** Compares each drawn invoice, then signs. */
async function verifyAndSign(page: Page) {
  await expect(page.getByText(/du contrôle au hasard restent/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Signer/ })).toHaveCount(0);
  const waiting = page.locator(".sample li").filter({ hasText: "À comparer" });
  for (let left = await waiting.count(); left > 0; left--) {
    await waiting.first().getByRole("link").click();
    await expect(page.getByRole("img", { name: /^Page 1/ })).toBeVisible();
    await expect(page.getByText("Écriture comptabilisée")).toBeVisible();
    await page.getByRole("button", { name: "Conforme" }).click();
    await expect(waiting).toHaveCount(left - 1);
  }
  await page.getByLabel("Votre mot de passe, à nouveau").fill("un mauvais mot de passe");
  await page.getByRole("button", { name: "Signer décembre 2026" }).click();
  await expect(page.getByText("Mot de passe incorrect. Rien n’a été signé.")).toBeVisible();
  await page.getByLabel("Votre mot de passe, à nouveau").fill(password);
  await page.getByRole("button", { name: "Signer décembre 2026" }).click();
  await expect(page.getByText(/^Signé par Responsable Démo/)).toBeVisible();
}

async function exported(page: Page, batch: number): Promise<string[]> {
  await page.getByRole("button", { name: /^Exporter/ }).click();
  const link = page.getByRole("link", { name: `Télécharger le lot ${batch} (CSV)` });
  await expect(link).toBeVisible();
  const [file] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(file.suggestedFilename()).toBe(`ecritures_0000001AAM000_2026-12_lot-${batch}.csv`);
  return readFileSync(await file.path(), "utf8").trim().split("\r\n");
}

// invoices.spec.ts, which runs first, approved 01.pdf in this company.
test("a month is verified, signed and exported, and a later entry cancels the signature", async ({ page }) => {
  test.setTimeout(90_000);
  await openDecember(page);
  await expect(page.getByText("✓ Débits et crédits sont égaux")).toBeVisible();
  await expect(page.getByRole("row", { name: /^401/ })).toContainText("2\u202f381,000");
  await verifyAndSign(page);
  const first = await exported(page, 1);
  expect(first).toHaveLength(5);
  expect(first[1]).toContain("ACH-2026-12-0001;02/12/2026;ACH;607;");
  await expect(page.getByText("Toutes les écritures de ce mois sont exportées.")).toBeVisible();

  // Undo the approval: the signature falls, and the invoice comes back to be corrected.
  await page.getByText("factures comptabilisées").click();
  await page.locator("details").getByRole("link", { name: "Électro Exemple Import" }).click();
  await expect(page.getByText(/^Ce mois est signé par/)).toBeVisible();
  await page.getByRole("button", { name: "Annuler l’approbation", exact: true }).click();
  await page.getByLabel("Raison de l’annulation").fill("Mauvais compte");
  await page.getByLabel("Raison de l’annulation").press("Enter");
  await expect(page.getByText(/^Approbation annulée par Responsable Démo.*Mauvais compte/)).toBeVisible();
  await page.getByLabel("Compte de charge").selectOption("606");
  await page.getByRole("button", { name: /^Vérifier ces valeurs/ }).click();
  await page.getByRole("button", { name: /^Approuver/ }).click();
  await expect(page.getByText("Écriture comptabilisée")).toBeVisible();

  await openDecember(page);
  await expect(page.getByText(/^Signature de Responsable Démo du .* annulée/)).toBeVisible();
  await expect(page.getByText("Compte : 607 → 606")).toBeVisible();
  await verifyAndSign(page);
  const second = await exported(page, 2);
  expect(second).toHaveLength(9); // the cancelled entry and the new one, nothing else
  expect(second[1]).toContain("ACH-2026-12-0002");
  expect(second[1]).toContain(";ACH-2026-12-0001;;");
});

test("an assistant can read the final page but not sign it", async ({ page }) => {
  await page.goto("/connexion");
  await page.getByLabel("E-mail").fill("assistant@demo.example");
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.getByRole("link", { name: "Comptoir Démo Négoce" }).click();
  await page.getByRole("link", { name: "Fin de mois" }).click();
  await page.getByRole("link", { name: "décembre 2026" }).click();
  await expect(page.getByRole("button")).toHaveCount(1); // only the way out: "Se déconnecter"
  await expect(page.getByText("Lot 1")).toBeVisible();
});
