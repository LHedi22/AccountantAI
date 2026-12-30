import Link from "next/link";
import { type Company, type Person, read } from "../../lib/api";
import { amount, day, type InboxRow, reason, STATES } from "../../lib/invoices";
import { Bar } from "../bar";

export default async function Inbox({ searchParams }: { searchParams: Promise<{ societe?: string | string[] }> }) {
  const [person, companies, all] = await Promise.all([read<Person>("/v1/session"), read<Company[]>("/v1/companies"), read<InboxRow[]>("/v1/inbox")]);
  const { societe } = await searchParams;
  const company = companies.find((c) => c.id === societe);
  const rows = company ? all.filter((r) => r.company_id === company.id) : all;
  return (
    <>
      <Bar person={person} />
      <main className="page wide">
        <h1>À revoir</h1>
        <nav className="tabs" aria-label="Société">
          <Link href="/a-revoir" aria-current={company ? undefined : "page"}>
            Toutes ({all.length})
          </Link>
          {companies.map((c) => (
            <Link key={c.id} href={`/a-revoir?societe=${c.id}`} aria-current={c === company ? "page" : undefined}>
              {c.name} ({all.filter((r) => r.company_id === c.id).length})
            </Link>
          ))}
        </nav>
        {rows.length === 0 ? (
          <p>Rien à revoir pour le moment.</p>
        ) : (
          <>
            <p className="empty">Les factures avec des doutes d’abord, puis les plus gros montants.</p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Facture</th>
                    <th scope="col">État</th>
                    <th scope="col">Pourquoi</th>
                    <th scope="col">Date</th>
                    <th scope="col" className="number">
                      Total (TND)
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <Link href={`/societes/${r.company_id}/factures/${r.id}`}>{r.supplier_name ?? r.supplier_tax_id ?? "Fournisseur à vérifier"}</Link>
                        <small>
                          {[r.invoice_number, r.file_name, company ? null : r.company_name].filter(Boolean).join(" · ")}
                        </small>
                      </td>
                      <td>
                        <span className={`state ${r.state}`}>{STATES[r.state]}</span>
                      </td>
                      <td>
                        {r.reasons.length === 0
                          ? "Tous les contrôles sont passés."
                          : r.reasons.map((x) => (
                              <span key={x} className="line">
                                {reason(x)}
                              </span>
                            ))}
                      </td>
                      <td>{day(r.invoice_date)}</td>
                      <td className="number">{amount(r.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </main>
    </>
  );
}
