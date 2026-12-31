import { execSync } from "node:child_process";
import { expect, type Page, test } from "@playwright/test";
import { approve, COMPANIES, openCompany, openInvoice, PASSWORD, READING, row, send, signIn } from "./steps";

const RESET = process.env.DEMO_RESET ?? "docker compose run --rm demo reset";
/** For a recorded run: shows what is happening, and leaves time to read. */
async function say(page: Page, words: string) {
  if (!process.env.DEMO_RECORD) return;
  await page.evaluate((text) => {
    const box = document.getElementById("say") ?? document.body.appendChild(Object.assign(document.createElement("div"), { id: "say" }));
    box.textContent = text;
    box.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:99;padding:14px 24px;background:#111;color:#fff;font:600 20px system-ui;text-align:center";
  }, words);
  await page.waitForTimeout(4000);
}

test("the whole demo, from the board to a cancelled signature", async ({ page, browser }) => {
  test.setTimeout(45 * 60_000);
  const start = Date.now();
  execSync(RESET, { cwd: `${__dirname}/../..`, stdio: "inherit" });
  const faults: string[] = [];
  page.on("pageerror", (e) => faults.push(`page: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && faults.push(`console: ${m.text()}`));
  page.on("response", (r) => r.status() >= 500 && faults.push(`${r.status()} ${r.url()}`));
  let last = Date.now();
  const step = async (name: string, body: () => Promise<void>) => {
    await test.step(name, body);
    console.log(`  ${name}: ${Math.round((Date.now() - last) / 1000)} s`);
    last = Date.now();
  };
  const read = async (file: string) => {
    await send(page, file);
    await expect(row(page, file)).toContainText("Lecture A");
    await say(page, "Deux lecteurs lisent la même page, chacun de son côté.");
    const from = Date.now();
    await expect(row(page, file)).toContainText("Prête à revoir", { timeout: READING });
    console.log(`  waited for reader A from ${(from - start) / 1000} to ${(Date.now() - start) / 1000} s`);
  };

  await step("1. board", async () => {
    await signIn(page);
    for (const name of Object.values(COMPANIES)) await expect(page.getByRole("row").filter({ hasText: name })).toBeVisible();
    await say(page, "1. Un comptable, trois sociétés, un mois.");
    const other = await browser.newContext();
    const assistant = await other.newPage();
    await signIn(assistant, "assistant");
    await expect(assistant.getByRole("row")).toHaveCount(2); // the title line and one company
    await other.close();
  });

  await step("2. a clean invoice", async () => {
    await openCompany(page, "comptoir");
    await say(page, "2. Une facture sans problème arrive.");
    await read("comptoir/01.pdf");
    await openInvoice(page, "comptoir", "01.pdf");
    await expect(page.getByLabel("Total TTC")).toHaveValue("2\u202f381,000");
    await page.getByLabel("Total TTC").focus();
    await expect(page.locator(".mark").first()).toBeVisible();
    await say(page, "Chaque valeur montre sa place sur la page.");
    await approve(page);
    await say(page, "Une personne a approuvé. L’écriture est comptabilisée.");
  });

  await step("3. the VAT error", async () => {
    await openInvoice(page, "comptoir", "07.pdf");
    await expect(page.getByText("La TVA ne correspond pas au taux applicable à la date de la facture.")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Approuver/ })).toHaveCount(0);
    await page.getByRole("button", { name: /^Vérifier ces valeurs/ }).click(); // insisting changes nothing
    await expect(page.getByText("La facture reste à vérifier :")).toBeVisible();
    await say(page, "3. TVA de 330 au lieu de 380 : la facture est arrêtée, et personne ne peut l’approuver ainsi.");
  });

  await step("4. what the platform is not sure of", async () => {
    await openInvoice(page, "comptoir", "10.jpg");
    await expect(page.getByLabel("Compte de charge")).toHaveValue("");
    const asked = await page.getByText("La nature de l’achat n’est pas claire").count();
    console.log(asked ? "  « Divers »: the LLM answered that it is not sure" : "  « Divers »: held because no LLM answered. Is the llm service running?");
    if (!asked) await expect(page.getByText(/^Le service qui interprète les descriptions/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Approuver/ })).toHaveCount(0);
    await say(page, "4. « Divers » : la plateforme ne devine pas, elle laisse le compte vide.");
    await openInvoice(page, "services", "19.pdf");
    await expect(page.getByText("Fournisseur inconnu pour cette société")).toBeVisible();
    await expect(page.getByLabel("Compte de charge")).toHaveValue("");
    await say(page, "Fournisseur jamais vu : aucun compte n’est proposé.");
  });

  await step("5. a correction is used for the next invoice", async () => {
    await openInvoice(page, "comptoir", "03.pdf");
    await page.getByLabel("Compte de charge").selectOption("607");
    await expect(page.getByLabel("Toujours utiliser ce compte pour ce fournisseur")).toBeChecked();
    await say(page, "5. Le comptable préfère un autre compte pour ce transporteur.");
    await page.getByRole("button", { name: /^Vérifier ces valeurs/ }).click();
    await expect(page.getByText(/^Valeurs vérifiées par Responsable Démo/)).toBeVisible();
    await approve(page);
    await openCompany(page, "comptoir");
    await read("comptoir/04.jpg");
    await openInvoice(page, "comptoir", "04.jpg");
    await expect(page.getByText("Compte probable : 607, d’après la consigne donnée pour ce fournisseur.")).toBeVisible();
    await expect(page.getByLabel("Compte de charge")).toHaveValue("607");
    await say(page, "La facture suivante de ce fournisseur utilise déjà la correction.");
    await approve(page);
  });

  await step("6. sign the month, then add an entry", async () => {
    const december = async () => {
      await openCompany(page, "cafe");
      await page.getByRole("link", { name: "Fin de mois" }).click();
      await page.getByRole("link", { name: "décembre 2026" }).click();
      await expect(page.getByRole("heading", { name: /^Vérification finale, décembre 2026/ })).toBeVisible();
    };
    await december();
    await say(page, "6. Avant de signer, trois factures tirées au hasard sont comparées.");
    const waiting = page.locator(".sample li").filter({ hasText: "À comparer" });
    await expect(waiting).toHaveCount(3);
    for (let left = 3; left > 0; left--) {
      await waiting.first().getByRole("link").click();
      await expect(page.getByRole("img", { name: /^Page 1/ })).toBeVisible();
      await page.getByRole("button", { name: "Conforme" }).click();
      await expect(waiting).toHaveCount(left - 1);
    }
    await page.getByLabel("Votre mot de passe, à nouveau").fill(PASSWORD);
    await page.getByRole("button", { name: "Signer décembre 2026" }).click();
    await expect(page.getByText(/^Signé par Responsable Démo/)).toBeVisible();
    await say(page, "Le mois est signé.");
    await openCompany(page, "cafe");
    await read("cafe/28.pdf");
    await openInvoice(page, "cafe", "28.pdf");
    await expect(page.getByText(/Approuver cette facture annulera cette signature/)).toBeVisible();
    await say(page, "Une facture de décembre arrive après la signature. L’écran prévient.");
    await approve(page);
    await december();
    await expect(page.getByText(/^Signature de Responsable Démo du .* annulée/)).toBeVisible();
    await page.getByText(/^Signature de Responsable Démo du .* annulée/).scrollIntoViewIfNeeded();
    await say(page, "La nouvelle écriture a annulé la signature : le mois doit être vérifié à nouveau.");
  });

  await step("7. ten invoices, one after the other", async () => {
    await say(page, "7. Dix factures d’une même société, à la suite.");
    for (const file of ["13.pdf", "14.pdf", "15.jpg", "16.pdf", "17.jpg", "21.pdf"]) {
      await openInvoice(page, "services", file);
      await approve(page);
    }
    await openInvoice(page, "services", "18.pdf"); // « Entretien clim bureau »: suggested by the LLM, or chosen by the person without it
    if ((await page.getByRole("button", { name: /^Approuver/ }).count()) === 0) {
      await page.getByLabel("Compte de charge").selectOption("615");
      await page.getByRole("button", { name: /^Vérifier ces valeurs/ }).click();
    }
    await expect(page.getByLabel("Compte de charge")).toHaveValue("615");
    await approve(page);
    await openInvoice(page, "services", "19.pdf");
    await page.getByLabel("Nom", { exact: true }).fill("Studio Exemple Affiches");
    await page.getByLabel("Compte de charge").selectOption("623");
    await page.getByRole("button", { name: /^Vérifier ces valeurs/ }).click();
    await approve(page);
    for (const [file, why, shown] of [["20.pdf", "wrong_company", "Adressée à une autre société"], ["22.pdf", "supplier_error", "Erreur du fournisseur"]] as const) {
      await openInvoice(page, "services", file);
      await expect(page.getByRole("button", { name: /^Approuver/ })).toHaveCount(0);
      await page.getByRole("button", { name: /^Rejeter/ }).click();
      await page.getByLabel("Raison du rejet").selectOption(why);
      await page.getByRole("button", { name: "Rejeter la facture" }).click();
      await expect(page.getByText(`Raison : ${shown}`)).toBeVisible();
    }
    await page.goto("/");
    const cells = page.getByRole("row").filter({ hasText: COMPANIES.services }).getByRole("cell");
    await expect(cells.nth(3)).toHaveText("0"); // nothing left to check
    await expect(cells.nth(5)).toHaveText("8"); // approved
    await expect(cells.nth(6)).toHaveText("2"); // rejected
    await say(page, "Huit approuvées, deux rejetées. Chaque décision a été prise par une personne.");
  });

  expect(faults).toEqual([]);
});
