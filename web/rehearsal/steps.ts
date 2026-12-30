import { readFileSync } from "node:fs";
import { basename } from "node:path";
import { expect, type Locator, type Page } from "@playwright/test";

type Answer = { file: string; company_tax_id: string; expected: { state: string; reasons: string[]; also_accepted: string[] } };

const demo = `${__dirname}/../../evaluation/demo`;
export const ANSWERS: Answer[] = JSON.parse(readFileSync(`${demo}/answers.json`, "utf8"));
/** Kept out of the preparation, because the demo sends them in front of the accountant. */
export const LIVE = ["comptoir/01.pdf", "comptoir/04.jpg", "cafe/28.pdf"];
export const COMPANIES = { comptoir: "Comptoir Démo Négoce", services: "Démo Services Conseil", cafe: "Café Démo" };
export type Company = keyof typeof COMPANIES;
export const PASSWORD = process.env.DEMO_PASSWORD ?? "";
/** One page without a graphics card can take a minute or two, and longer on a small laptop. */
export const READING = 10 * 60_000;

export async function signIn(page: Page, user = "responsable") {
  await page.goto("/connexion");
  await page.getByLabel("E-mail").fill(`${user}@demo.example`);
  await page.getByLabel("Mot de passe").fill(PASSWORD);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("heading", { name: "Vos sociétés" })).toBeVisible();
}

export async function openCompany(page: Page, company: Company) {
  await page.goto("/");
  await page.getByRole("link", { name: COMPANIES[company] }).click();
  await expect(page.getByRole("heading", { name: COMPANIES[company] })).toBeVisible();
}

export async function send(page: Page, ...files: string[]) {
  await page.locator("input[type=file]").setInputFiles(files.map((f) => `${demo}/files/${f}`));
}

/** The line of one file in the company's list. */
export const row = (page: Page, file: string): Locator => page.getByRole("row").filter({ hasText: basename(file) });

export async function openInvoice(page: Page, company: Company, file: string) {
  await openCompany(page, company);
  await row(page, file).getByRole("link", { name: basename(file) }).click();
  await expect(page.getByRole("img", { name: /^Page 1/ })).toBeVisible();
}

export async function approve(page: Page) {
  await page.getByRole("button", { name: /^Approuver/ }).click();
  await expect(page.getByText("Écriture comptabilisée")).toBeVisible();
}
