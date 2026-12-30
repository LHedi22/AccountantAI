import Link from "next/link";
import { type Person, read } from "../../../../../lib/api";
import { amount, day, type InvoiceDetail, type Reading, reason, STATES } from "../../../../../lib/invoices";
import { Bar } from "../../../../bar";
import { ProposedEntry } from "./proposal";
import { ReadAgain } from "./read-again";

const NAMES: Record<string, string> = {
  supplier_tax_id: "Matricule du fournisseur",
  buyer_tax_id: "Matricule du client",
  invoice_number: "Numéro",
  invoice_date: "Date",
  net: "Total HT",
  vat: "TVA",
  stamp: "Droit de timbre",
  total: "Total TTC",
  fodec: "FODEC",
};
const AMOUNTS = ["net", "stamp", "total", "fodec"];

function text(field: string, value: unknown): string {
  if (AMOUNTS.includes(field)) return amount(Number(value));
  if (field === "vat")
    return Object.entries(JSON.parse(String(value)) as Record<string, number>)
      .map(([rate, vat]) => `${amount(vat)} (${rate} %)`)
      .join(" + ");
  return field === "invoice_date" ? day(String(value)) : String(value);
}

function Seen({ field, reading }: { field: string; reading: Reading | null }) {
  if (!reading) return <span className="empty">Non trouvé</span>;
  if (reading.value === null) return <span className="empty">Incertain : « {reading.seen} »</span>;
  return <>{text(field, reading.value)}</>;
}

export default async function InvoicePage({ params }: { params: Promise<{ societe: string; facture: string }> }) {
  const { societe, facture } = await params;
  const path = `/v1/companies/${encodeURIComponent(societe)}/invoices/${encodeURIComponent(facture)}`;
  const [person, invoice] = await Promise.all([read<Person>("/v1/session"), read<InvoiceDetail>(path)]);
  return (
    <>
      <Bar person={person} />
      <main className="page wide">
        <p>
          <Link href={`/societes/${societe}`}>← Toutes les factures</Link>
        </p>
        <h1>{invoice.file_name}</h1>
        <p>
          <span className={`state ${invoice.state}`}>{STATES[invoice.state]}</span>
        </p>
        {invoice.reasons.length > 0 && (
          <ul>
            {invoice.reasons.map((r) => (
              <li key={r}>{reason(r)}</li>
            ))}
          </ul>
        )}
        {invoice.duplicate_of && (
          <p>
            Autre facture : <Link href={`/societes/${societe}/factures/${invoice.duplicate_of}`}>{invoice.duplicate_of_name}</Link>
          </p>
        )}
        {invoice.account && (
          <p>
            Compte probable : <strong>{invoice.account}</strong>,{" "}
            {invoice.account_from === "nature" ? `d’après les mots « ${invoice.words} »` : "d’après les achats précédents chez ce fournisseur"}.
          </p>
        )}
        {invoice.proposal && <ProposedEntry proposal={invoice.proposal} />}
        <h2>Valeurs lues</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Champ</th>
                <th scope="col">Lecture A</th>
                <th scope="col">Lecture B</th>
                <th scope="col">Valeur retenue</th>
              </tr>
            </thead>
            <tbody>
              {invoice.fields
                .filter((f) => f.field in NAMES)
                .map((f) => (
                  <tr key={f.field}>
                    <th scope="row">{NAMES[f.field]}</th>
                    <td>
                      <Seen field={f.field} reading={f.a} />
                    </td>
                    <td>
                      <Seen field={f.field} reading={f.b} />
                    </td>
                    <td>{f.agreed && f.a ? <strong>{text(f.field, f.a.value)}</strong> : <span className="empty">À vérifier</span>}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {invoice.state === "held" && <ReadAgain path={path} version={invoice.version} back={`/societes/${societe}`} />}
      </main>
    </>
  );
}
