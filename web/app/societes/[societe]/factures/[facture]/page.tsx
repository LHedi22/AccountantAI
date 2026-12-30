import Link from "next/link";
import { type Company, type Person, read } from "../../../../../lib/api";
import type { Account, InboxRow, InvoiceDetail } from "../../../../../lib/invoices";
import { Bar } from "../../../../bar";
import { Review } from "./review";

export default async function InvoicePage({ params }: { params: Promise<{ societe: string; facture: string }> }) {
  const { societe, facture } = await params;
  const base = `/v1/companies/${encodeURIComponent(societe)}`;
  const path = `${base}/invoices/${encodeURIComponent(facture)}`;
  const [person, company, invoice, accounts, inbox] = await Promise.all([
    read<Person>("/v1/session"),
    read<Company>(base),
    read<InvoiceDetail>(path),
    read<Account[]>(`${base}/accounts`),
    read<InboxRow[]>("/v1/inbox"),
  ]);
  // The invoice after this one in the same company's list, or the first one that is left.
  const waiting = inbox.filter((r) => r.company_id === company.id);
  const here = waiting.findIndex((r) => r.id === invoice.id);
  const next = waiting[here + 1] ?? waiting.find((r) => r.id !== invoice.id);
  return (
    <>
      <Bar person={person} />
      <main className="page full">
        <p>
          <Link href={`/a-revoir?societe=${company.id}`}>← À revoir</Link> · <Link href={`/societes/${company.id}`}>{company.name}</Link>
        </p>
        <Review key={invoice.id} path={path} company={company.id} invoice={invoice} accounts={accounts} next={next?.id ?? null} />
      </main>
    </>
  );
}
