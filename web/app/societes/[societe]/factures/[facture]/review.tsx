"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { type Account, amount, day, type InvoiceDetail, moment, reason, REJECTIONS, STATES } from "../../../../../lib/invoices";
import { Document } from "./document";
import { ReviewForm } from "./form";
import { ProposedEntry } from "./proposal";

const FAILED: Record<string, string> = {
  version_changed: "Cette facture a changé entre-temps. La page vient d’être mise à jour : vérifiez-la à nouveau.",
  wrong_state: "Cette facture a changé entre-temps. La page vient d’être mise à jour : vérifiez-la à nouveau.",
  month_closed: "Ce mois est déjà déclaré : cette facture ne peut plus y entrer.",
  note_missing: "Précisez la raison du rejet.",
  role_not_allowed: "Seul un responsable ou un collaborateur confirmé peut annuler une approbation.",
};
const SHORTCUTS = [
  ["C", "aller à la première valeur à vérifier"],
  ["Entrée", "dans un champ : vérifier les valeurs"],
  ["Échap", "quitter un champ"],
  ["A puis Entrée", "approuver"],
  ["R", "rejeter"],
  ["S", "facture suivante"],
];

/** True while the person types, so that a letter is never taken for a shortcut. */
function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target instanceof HTMLInputElement) return !["checkbox", "radio"].includes(target.type);
  return ["SELECT", "TEXTAREA"].includes(target.tagName);
}

export function Review({ path, company, invoice, accounts, next, mayReverse, children }: {
  path: string;
  company: string;
  invoice: InvoiceDetail;
  accounts: Account[];
  next: string | null;
  mayReverse: boolean;
  children?: ReactNode; // the random check, when the invoice was opened for it
}) {
  const router = useRouter();
  const [following] = useState(next); // kept, because this invoice leaves the list once it is settled
  const [active, setActive] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const seconds = useRef(0);
  const approve = useRef<HTMLButtonElement>(null);
  const forward = useRef<HTMLAnchorElement>(null);
  const top = useRef<HTMLHeadingElement>(null);
  const { state } = invoice;
  const open = state === "held" || state === "ready";
  const posted = state === "approved" || state === "exported";
  const reading = state === "received" || state === "reading";

  useEffect(() => {
    const timer = setInterval(() => {
      if (open && document.visibilityState === "visible") seconds.current += 1;
      if (reading) router.refresh();
    }, reading ? 2000 : 1000);
    return () => clearInterval(timer);
  }, [open, reading, router]);

  const refreshed = useCallback(
    (text = "") => {
      setMessage(text);
      setDirty(false);
      setActive(null);
      router.refresh();
    },
    [router],
  );

  // Once settled, one more Enter opens the next invoice.
  const before = useRef(state);
  useEffect(() => {
    if (before.current === state) return;
    before.current = state;
    setRejecting(false);
    setUndoing(false);
    if (state === "approved" || state === "rejected") forward.current?.focus();
    else top.current?.focus();
  }, [state]);

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === "Escape" && e.target instanceof HTMLElement) {
        e.target.blur();
        setRejecting(false);
        setUndoing(false);
        return;
      }
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return;
      const k = e.key.toLowerCase();
      if (k === "a" && approve.current) {
        if (approve.current.disabled) setMessage("Vérifiez d’abord les valeurs modifiées.");
        else approve.current.focus();
      } else if (k === "c" && open) {
        const fields = [...document.querySelectorAll<HTMLInputElement | HTMLSelectElement>("#review input, #review select")];
        (fields.find((f) => !f.checkValidity()) ?? fields[0])?.focus();
      } else if (k === "r" && open) setRejecting(true);
      else if (k === "s") forward.current?.click();
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open]);

  async function act(action: string, body: object = {}) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    const answer = await fetch(`${path}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: invoice.version, ...body }),
    }).catch(() => null);
    setBusy(false);
    if (answer?.status === 401) return window.location.assign("/connexion");
    const found = answer?.status === 204 || answer?.status === 202 ? null : await answer?.json().catch(() => null);
    if (answer?.ok) {
      const copies = found?.copies_back ?? 0;
      refreshed(copies ? `${copies} copie(s) de cette facture sont revenues dans « À revoir ».` : "");
    } else if (answer?.status === 409 && found?.error !== "month_closed") refreshed(FAILED[found?.error] ?? FAILED.version_changed);
    else setMessage(FAILED[found?.error] ?? "Le service ne répond pas. Rien n’a été enregistré. Réessayez.");
  }

  function reject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void act("reject", { reason: form.get("reason"), note: form.get("note"), seconds: seconds.current });
  }

  return (
    <div className="review">
      <Document path={path} invoice={invoice} active={active} />
      <div className="panel">
        <h1 ref={top} tabIndex={-1}>
          {invoice.supplier_name ?? invoice.form.new_supplier?.name ?? "Fournisseur à vérifier"} <span className={`state ${state}`}>{STATES[state]}</span>
        </h1>
        <p className="empty">
          {[invoice.file_name, invoice.invoice_number, day(invoice.invoice_date), invoice.total !== null && `${amount(invoice.total)} TND`].filter(Boolean).join(" · ")}
        </p>
        {invoice.reasons.length > 0 && (
          <ul className="reasons">
            {invoice.reasons.map((r) => (
              <li key={r}>{reason(r)}</li>
            ))}
          </ul>
        )}
        {invoice.duplicate_of && (
          <p>
            Autre facture : <Link href={`/societes/${company}/factures/${invoice.duplicate_of}`}>{invoice.duplicate_of_name}</Link>
          </p>
        )}
        {invoice.review && (
          <p>
            Valeurs vérifiées par {invoice.review.by}, le {moment(invoice.review.at)}.
          </p>
        )}
        {invoice.approval && (
          <p>
            Approuvée par {invoice.approval.by}, le {moment(invoice.approval.at)}.
          </p>
        )}
        {invoice.reversals.map((r) => (
          <p key={r.at}>
            Approbation annulée par {r.by}, le {moment(r.at)}. Raison : {r.reason}
          </p>
        ))}
        {children}
        {state === "rejected" && (
          <p>
            Raison : {REJECTIONS[invoice.rejected_for ?? "other"]}. {invoice.reject_note}
          </p>
        )}
        {invoice.proposal && (state === "ready" || posted) && (
          <ProposedEntry proposal={invoice.proposal} posted={state !== "ready"} stale={dirty} />
        )}

        <div role="status">{message && <p className="notice">{message}</p>}</div>
        {invoice.month_signed && (state === "ready" || posted) && (
          <p className="warning">
            Ce mois est signé par {invoice.month_signed.by}, le {moment(invoice.month_signed.at)}.{" "}
            {posted ? "Annuler l’approbation" : "Approuver cette facture"} annulera cette signature : le mois devra être vérifié et signé à nouveau.
          </p>
        )}
        <div className="actions">
          {state === "ready" && (
            <button ref={approve} type="button" disabled={busy || dirty} onClick={() => act("approve", { seconds: seconds.current })}>
              Approuver et comptabiliser <kbd>A</kbd>
            </button>
          )}
          {open && (
            <button type="button" className="quiet danger" aria-expanded={rejecting} onClick={() => setRejecting(!rejecting)}>
              Rejeter <kbd>R</kbd>
            </button>
          )}
          {state === "held" && (
            <button type="button" className="quiet" disabled={busy} onClick={() => act("read-again")}>
              Relancer la lecture
            </button>
          )}
          {state === "ready" && (
            <button type="button" className="quiet" disabled={busy} onClick={() => act("take-back")}>
              Mettre en attente
            </button>
          )}
          {(state === "duplicate" || state === "rejected") && (
            <button type="button" className="quiet" disabled={busy} onClick={() => act("take-back")}>
              {state === "duplicate" ? "Ce n’est pas un doublon" : "Annuler le rejet"}
            </button>
          )}
          {posted && mayReverse && (
            <button type="button" className="quiet danger" aria-expanded={undoing} onClick={() => setUndoing(!undoing)}>
              Annuler l’approbation
            </button>
          )}
          <Link ref={forward} className={open || reading ? "button quiet" : "button"} href={following ? `/societes/${company}/factures/${following}` : `/a-revoir?societe=${company}`}>
            {following ? "Facture suivante" : "Retour à la liste"} <kbd>S</kbd>
          </Link>
        </div>
        {open && rejecting && (
          <form className="reject" onSubmit={reject}>
            <label htmlFor="reason">Raison du rejet</label>
            <select id="reason" name="reason" required autoFocus defaultValue="">
              <option value="">Choisir…</option>
              {Object.entries(REJECTIONS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
            <label htmlFor="note">Précision</label>
            <input id="note" name="note" maxLength={500} autoComplete="off" />
            <button type="submit" className="danger" disabled={busy}>
              Rejeter la facture
            </button>
          </form>
        )}

        {posted && undoing && (
          <form
            className="reject"
            onSubmit={(e) => {
              e.preventDefault();
              void act("reverse", { reason: new FormData(e.currentTarget).get("why") });
            }}
          >
            <p>
              Rien n’est effacé : une écriture inverse, à la même date, annule la première. La facture revient dans « À revoir ».
              {state === "exported" && " L’écriture est déjà exportée : l’annulation sera dans le prochain export."}
            </p>
            <label htmlFor="why">Raison de l’annulation</label>
            <input id="why" name="why" required pattern=".*\S.*" maxLength={500} autoComplete="off" autoFocus />
            <button type="submit" className="danger" disabled={busy}>
              Annuler l’approbation et l’écriture
            </button>
          </form>
        )}

        {open && (
          <ReviewForm
            key={invoice.version}
            path={path}
            invoice={invoice}
            accounts={accounts}
            onActive={setActive}
            onDirty={setDirty}
            onSaved={refreshed}
            onConflict={() => refreshed(FAILED.version_changed)}
          />
        )}
        <details>
          <summary>Raccourcis clavier</summary>
          <ul>
            {SHORTCUTS.map(([k, what]) => (
              <li key={k}>
                <kbd>{k}</kbd> {what}
              </li>
            ))}
          </ul>
        </details>
        <p className="empty">Fiabilité des lectures : pas encore mesurée sur de vraies factures. Chaque facture doit donc être revue par une personne.</p>
      </div>
    </div>
  );
}
