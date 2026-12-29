"use client";

import { type FormEvent, useState } from "react";

const MESSAGES: Record<number, string> = {
  401: "E-mail ou mot de passe incorrect.",
  422: "Vérifiez l’e-mail et le mot de passe saisis.",
  429: "Trop de tentatives. Réessayez dans 15 minutes.",
};

export default function SignIn() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    const answer = await fetch("/v1/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
    }).catch(() => null);
    if (answer?.ok) {
      window.location.assign("/");
      return;
    }
    setBusy(false);
    setError(MESSAGES[answer?.status ?? 0] ?? "Le service ne répond pas. Réessayez dans un instant.");
  }

  return (
    <main className="sign-in">
      {/* method="post" keeps the password out of the address bar if the page's script has not loaded yet. */}
      <form method="post" onSubmit={submit}>
        <h1>AccountantAI</h1>
        <label htmlFor="email">E-mail</label>
        <input id="email" name="email" type="email" autoComplete="username" required autoFocus />
        <label htmlFor="password">Mot de passe</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required />
        <p role="alert" className="error">
          {error}
        </p>
        <button type="submit" disabled={busy}>
          {busy ? "Connexion…" : "Se connecter"}
        </button>
      </form>
    </main>
  );
}
