"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

const FAILED: Record<string, string> = {
  figures_changed: "Les chiffres ont changé depuis l’ouverture de la page. Elle vient d’être mise à jour : vérifiez-la à nouveau.",
  open_items: "Une facture est arrivée entre-temps. La page vient d’être mise à jour.",
  sample_unchecked: "Le contrôle au hasard n’est pas terminé. La page vient d’être mise à jour.",
  already_signed: "Ce mois est déjà signé.",
  month_not_over: "Le mois n’est pas terminé.",
  nothing_to_sign: "Ce mois ne contient aucune écriture.",
  totals_differ: "Les totaux ne concordent pas. Signalez ce problème.",
  not_signed: "La signature a été annulée entre-temps. Vérifiez et signez à nouveau.",
  nothing_to_export: "Toutes les écritures sont déjà exportées.",
  wrong_password: "Mot de passe incorrect. Rien n’a été signé.",
  too_many_attempts: "Trop d’essais. Attendez 15 minutes.",
  role_not_allowed: "Seul un responsable ou un collaborateur confirmé peut faire cela.",
};

/** Sends one action, then shows the page as it is now. */
function useAction(url: string) {
  const router = useRouter();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function send(body: object = {}) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    const answer = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
    setBusy(false);
    if (answer?.status === 401) return window.location.assign("/connexion");
    if (!answer?.ok) {
      const found = await answer?.json().catch(() => null);
      setMessage(FAILED[found?.error] ?? "Le service ne répond pas. Rien n’a été enregistré. Réessayez.");
    }
    if (answer?.ok || answer?.status === 409) router.refresh();
  }
  return { send, busy, message };
}

export function Sign({ path, snapshot, month }: { path: string; snapshot: string; month: string }) {
  const { send, busy, message } = useAction(`${path}/sign`);
  const [password, setPassword] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    void send({ snapshot, password });
    setPassword("");
  }
  return (
    <form className="sign" onSubmit={submit}>
      <p>En signant, vous confirmez avoir vérifié toutes les écritures de {month} affichées sur cette page.</p>
      <label htmlFor="password">Votre mot de passe, à nouveau</label>
      <input id="password" type="password" required maxLength={200} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <div role="alert">{message && <p className="notice">{message}</p>}</div>
      <button type="submit" disabled={busy}>
        {busy ? "Signature…" : `Signer ${month}`}
      </button>
    </form>
  );
}

export function Export({ path, entries }: { path: string; entries: number }) {
  const { send, busy, message } = useAction(`${path}/exports`);
  return (
    <>
      <p>Le fichier contient seulement les écritures qui n’ont jamais été exportées. Il reste disponible ici, et peut être téléchargé à nouveau.</p>
      <button type="button" disabled={busy} onClick={() => send()}>
        {busy ? "Préparation…" : `Exporter ${entries} écriture(s)`}
      </button>
      <div role="alert">{message && <p className="notice">{message}</p>}</div>
    </>
  );
}
