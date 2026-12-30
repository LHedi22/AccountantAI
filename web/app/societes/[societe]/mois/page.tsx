import Link from "next/link";
import { type Company, type Person, read } from "../../../../lib/api";
import { moment } from "../../../../lib/invoices";
import { type MonthRow, monthName } from "../../../../lib/months";
import { Bar } from "../../../bar";
import { CompanyTabs } from "../tabs";

export default async function MonthsPage({ params }: { params: Promise<{ societe: string }> }) {
  const path = `/v1/companies/${encodeURIComponent((await params).societe)}`;
  const [person, company, months] = await Promise.all([read<Person>("/v1/session"), read<Company>(path), read<MonthRow[]>(`${path}/months`)]);
  return (
    <>
      <Bar person={person} />
      <main className="page wide">
        <h1>{company.name}</h1>
        <CompanyTabs company={company.id} here="mois" />
        {months.length === 0 ? (
          <p>Aucun mois pour le moment. Un mois apparaît dès qu’une de ses factures est lue.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Mois</th>
                  <th scope="col" className="number">Écritures</th>
                  <th scope="col" className="number">Factures à traiter</th>
                  <th scope="col">Signature</th>
                  <th scope="col" className="number">Écritures à exporter</th>
                </tr>
              </thead>
              <tbody>
                {months.map((m) => (
                  <tr key={m.month}>
                    <td>
                      <Link href={`/societes/${company.id}/mois/${m.month}`}>{monthName(m.month)}</Link>
                    </td>
                    <td className="number">{m.entries}</td>
                    <td className="number">{m.open}</td>
                    <td>{m.signed_at ? `${m.signed_by}, le ${moment(m.signed_at)}` : "Non signé"}</td>
                    <td className="number">{m.to_export}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </>
  );
}
