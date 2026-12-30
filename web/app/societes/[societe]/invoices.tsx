"use client";

import Link from "next/link";
import { type DragEvent, useCallback, useEffect, useState } from "react";
import { amount, day, type Invoice, reason, STATES } from "../../../lib/invoices";

const REFUSED: Record<number, string> = {
  401: "Votre session a expiré. Reconnectez-vous.",
  403: "Vous n’avez pas accès à cette société.",
  413: "Fichier trop lourd : 10 Mo au maximum.",
  415: "Format non accepté : envoyez un PDF, un JPEG ou un PNG.",
};

const MAX_BYTES = 10 * 1024 * 1024; // the API has the same limit

const busy = (i: Invoice) => i.state === "received" || i.state === "reading";

function Progress({ steps }: { steps: Invoice["steps"] }) {
  const shown = [
    ["Ouverture", steps?.open],
    ["Lecture A", steps?.read_a],
    ["Lecture B", steps?.read_b],
    ...(steps?.interpret ? [["Interprétation", steps.interpret] as const] : []), // only when past purchases do not settle the account
    ["Contrôles", steps?.check],
  ] as const;
  return (
    <ol className="steps">
      {shown.map(([name, state]) => (
        <li key={name} className={state ?? "waiting"}>
          {name} {state === "done" ? "✓" : state === "failed" ? "✕" : "…"}
        </li>
      ))}
    </ol>
  );
}

export function Invoices({ company, initial }: { company: string; initial: Invoice[] }) {
  const path = `/v1/companies/${company}`;
  const [invoices, setInvoices] = useState(initial);
  const [messages, setMessages] = useState<string[]>([]);
  const [sending, setSending] = useState(0);
  const [over, setOver] = useState(false);
  const [stale, setStale] = useState(false);

  const refresh = useCallback(async () => {
    const answer = await fetch(`${path}/invoices`).catch(() => null);
    if (answer?.status === 401) window.location.assign("/connexion");
    if (answer?.ok) setInvoices(await answer.json());
    setStale(!answer?.ok);
  }, [path]);

  const waiting = invoices.some(busy);
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, [waiting, refresh]);

  async function send(files: File[]) {
    setMessages([]);
    setSending(files.length);
    for (const file of files) {          // one after the other, so that they arrive in the order chosen
      if (file.size > MAX_BYTES) {
        setMessages((m) => [...m, `${file.name} : ${REFUSED[413]}`]);
        setSending((n) => n - 1);
        continue;
      }
      const answer = await fetch(`${path}/documents`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name.slice(0, 200)) },
        body: file,
      }).catch(() => null);
      const note = answer?.ok
        ? (await answer.json()).already_there && "déjà reçu, rien n’a été ajouté."
        : (REFUSED[answer?.status ?? 0] ?? "Envoi impossible. Réessayez.");
      if (note) setMessages((m) => [...m, `${file.name} : ${note}`]);
      setSending((n) => n - 1);
      await refresh();
    }
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    if (!sending) void send([...event.dataTransfer.files]);
  }

  return (
    <>
      <label
        className={over ? "drop over" : "drop"}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <strong>{sending ? `Envoi en cours, ${sending} restant(s)…` : "Déposez vos factures ici, ou cliquez pour les choisir"}</strong>
        <span>PDF, JPEG ou PNG, 10 Mo au maximum. Une facture d’une page par fichier.</span>
        <input
          type="file"
          multiple
          accept="application/pdf,image/jpeg,image/png"
          disabled={sending > 0}
          onChange={(e) => {
            void send([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
      </label>
      <div role="status">
        {messages.map((m) => (
          <p key={m} className="notice">
            {m}
          </p>
        ))}
        {stale && <p className="notice">La liste n’est plus à jour : le service ne répond pas.</p>}
      </div>
      {invoices.length === 0 ? (
        <p>Aucune facture reçue pour cette société.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Fichier</th>
                <th scope="col">État</th>
                <th scope="col">Fournisseur</th>
                <th scope="col">Numéro</th>
                <th scope="col">Date</th>
                <th scope="col" className="number">
                  Total (TND)
                </th>
              </tr>
            </thead>
            <tbody>
              {invoices.map((i) => (
                <tr key={i.id}>
                  <td>
                    <Link href={`/societes/${company}/factures/${i.id}`}>{i.file_name}</Link>
                  </td>
                  <td>
                    <span className={`state ${i.state}`}>{STATES[i.state]}</span>
                    {busy(i) && <Progress steps={i.steps} />}
                    {i.duplicate_of_name && <small>Voir {i.duplicate_of_name}</small>}
                    {i.state === "held" && i.reasons.map((r) => <small key={r}>{reason(r)}</small>)}
                  </td>
                  <td>{i.supplier_name ?? i.supplier_tax_id}</td>
                  <td>{i.invoice_number}</td>
                  <td>{day(i.invoice_date)}</td>
                  <td className="number">{amount(i.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
