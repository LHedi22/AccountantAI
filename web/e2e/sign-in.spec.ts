import { expect, test } from "@playwright/test";

const password = process.env.DEMO_PASSWORD ?? "";

async function signIn(page: import("@playwright/test").Page, email: string, secret: string) {
  await page.goto("/connexion");
  await page.getByLabel("E-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(secret);
  await page.getByRole("button", { name: "Se connecter" }).click();
}

test("a visitor is sent to the sign-in page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/connexion$/);
});

test("a wrong password is explained in French", async ({ page }) => {
  await signIn(page, "responsable@demo.example", "wrong");
  await expect(page.getByText("E-mail ou mot de passe incorrect.")).toBeVisible();
});

test("the owner sees three companies, then signs out", async ({ page }) => {
  await signIn(page, "responsable@demo.example", password);
  await expect(page.getByRole("heading", { name: "Vos sociétés" })).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(3);
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page).toHaveURL(/\/connexion$/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/connexion$/);
});

test("the assistant sees only their company", async ({ page }) => {
  await signIn(page, "assistant@demo.example", password);
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await expect(page.getByRole("cell", { name: "Comptoir Démo Négoce" })).toBeVisible();
});
