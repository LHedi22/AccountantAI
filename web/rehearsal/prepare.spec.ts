import { basename } from "node:path";
import { expect, test } from "@playwright/test";
import { ANSWERS, approve, type Company, COMPANIES, LIVE, openCompany, openInvoice, READING, row, send, signIn } from "./steps";

const names = Object.keys(COMPANIES) as Company[];

test("every invoice that is read before the demo ends as expected", async ({ page }) => {
  test.setTimeout(90 * 60_000);
  await signIn(page);
  const files = (c: Company) => ANSWERS.filter((a) => a.file.startsWith(`${c}/`) && !LIVE.includes(a.file));
  for (const c of names) {
    await openCompany(page, c);
    await send(page, ...files(c).map((a) => a.file));
    await expect(page.getByText(/^Envoi en cours/)).toHaveCount(0, { timeout: 60_000 });
    await expect(page.getByRole("row")).toHaveCount(files(c).length + 1);
  }
  const wrong: string[] = [];
  for (const c of names) {
    await openCompany(page, c);
    const company = page.url().split("/").pop();
    for (const { file, expected } of files(c)) {
      await expect(row(page, file)).not.toContainText(/Reçue|Lecture en cours/, { timeout: READING });
      const list: { file_name: string; state: string; reasons: string[] }[] = await (await page.request.get(`/v1/companies/${company}/invoices`)).json();
      const got = list.find((i) => i.file_name === basename(file))!;
      const accepted = [...expected.reasons, ...expected.also_accepted];
      const right = got.state === expected.state && got.reasons.every((r) => accepted.includes(r)) && (expected.reasons.length === 0 || got.reasons.length > 0);
      console.log(`${right ? "ok   " : "WRONG"} ${file} ${got.state} ${got.reasons.join(", ")}`);
      if (!right) wrong.push(file);
    }
  }
  expect(wrong).toEqual([]);
});

test("the café's December is settled, except for the invoice that arrives during the demo", async ({ page }) => {
  test.setTimeout(3 * 60_000);
  await signIn(page);
  for (const file of ["23.pdf", "24.jpg", "25.pdf", "26.pdf", "27.jpg", "29.pdf"]) {
    await openInvoice(page, "cafe", file);
    await approve(page);
  }
  await openInvoice(page, "cafe", "30.jpg");
  await page.keyboard.press("r");
  await page.getByLabel("Raison du rejet").selectOption("unreadable");
  await page.getByRole("button", { name: "Rejeter la facture" }).click();
  await expect(page.getByText("Raison : Illisible")).toBeVisible();
});
