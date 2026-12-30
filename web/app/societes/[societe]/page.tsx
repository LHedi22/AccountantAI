import { type Company, type Person, read } from "../../../lib/api";
import type { Invoice } from "../../../lib/invoices";
import { Bar } from "../../bar";
import { Invoices } from "./invoices";
import { CompanyTabs } from "./tabs";

export default async function CompanyPage({ params }: { params: Promise<{ societe: string }> }) {
  const path = `/v1/companies/${encodeURIComponent((await params).societe)}`;
  const [person, company, invoices] = await Promise.all([read<Person>("/v1/session"), read<Company>(path), read<Invoice[]>(`${path}/invoices`)]);
  return (
    <>
      <Bar person={person} />
      <main className="page wide">
        <h1>{company.name}</h1>
        <CompanyTabs company={company.id} here="factures" />
        <Invoices company={company.id} initial={invoices} />
      </main>
    </>
  );
}
