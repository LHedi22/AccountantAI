import Link from "next/link";
import { type Company, type Person, read } from "../../../../../lib/api";
import type { Account, InboxRow, InvoiceDetail } from "../../../../../lib/invoices";
import type { Verification } from "../../../../../lib/months";
import { Bar } from "../../../../bar";
import { Review } from "./review";
import { SampleCheck } from "./sample";

export default async function InvoicePage({ params, searchParams }: {
  params: Promise<{ societe: string; facture: string }>;
  searchParams: Promise<{ controle?: string | string[] }>;
}) {
  const { societe, facture } = await params;
  const { controle } = await searchParams;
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
  // Opened from the random check of a month: only an invoice that was really drawn can be confirmed.
  const month = typeof controle === "string" ? await read<Verification>(`${base}/months/${encodeURIComponent(controle)}/verification`) : null;
  const drawn = month?.may_sign ? month.sample.find((s) => s.id === invoice.id) : undefined;
  return (
    <>
      <Bar person={person} />
      <main className="page full">
        <p>
          <Link href={`/a-revoir?societe=${company.id}`}>← À revoir</Link> · <Link href={`/societes/${company.id}`}>{company.name}</Link>
        </p>
        <Review key={invoice.id} path={path} company={company.id} invoice={invoice} accounts={accounts} next={next?.id ?? null} mayReverse={person.role !== "assistant"}>
          {month && drawn && <SampleCheck company={company.id} month={month.month} invoice={invoice.id} snapshot={month.snapshot} checked={drawn.checked} />}
        </Review>
      </main>
    </>
  );
}
