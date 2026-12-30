"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { monthName } from "../../../../../lib/months";

/** Shown when this invoice was drawn for the random check before a signature. */
export function SampleCheck({ company, month, invoice, snapshot, checked }: { company: string; month: string; invoice: string; snapshot: string; checked: boolean }) {
  const router = useRouter();
  const [message, setMessage] = useState("");
  const back = `/societes/${company}/mois/${month}`;
  async function confirm() {
    const answer = await fetch(`/v1/companies/${company}/months/${month}/sample/${invoice}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ snapshot }),
    }).catch(() => null);
    if (answer?.status === 401) return window.location.assign("/connexion");
    if (answer?.ok) return router.push(back);
    setMessage(answer?.status === 409 ? "Les chiffres du mois ont changé. Revenez à la vérification finale : le tirage est peut-être différent." : "Le service ne répond pas. Rien n’a été enregistré.");
  }
  return (
    <section className="control">
      <h2>Contrôle au hasard, {monthName(month)}</h2>
      <p>Comparez la page avec l’écriture : fournisseur, date, montants et compte. En cas d’erreur, annulez l’approbation.</p>
      <div className="actions">
        {checked ? (
          <span className="good">✓ Vous avez déjà confirmé cette facture.</span>
        ) : (
          <button type="button" onClick={confirm}>
            Conforme
          </button>
        )}
        <a className="button quiet" href={back}>
          Retour à la vérification
        </a>
      </div>
      <div role="alert">{message && <p className="notice">{message}</p>}</div>
    </section>
  );
}
