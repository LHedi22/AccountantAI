import Link from "next/link";
import { type Company, type Person, read } from "../lib/api";
import { Bar } from "./bar";

export default async function Companies() {
  const [person, companies] = await Promise.all([read<Person>("/v1/session"), read<Company[]>("/v1/companies")]);
  return (
    <>
      <Bar person={person} />
      <main className="page">
        <h1>Vos sociétés</h1>
        {companies.length === 0 ? (
          <p>Aucune société ne vous est attribuée. Demandez l’accès au responsable du cabinet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Société</th>
                <th scope="col">Matricule fiscal</th>
              </tr>
            </thead>
            <tbody>
              {companies.map((c) => (
                <tr key={c.id}>
                  <td>
                    <Link href={`/societes/${c.id}`}>{c.name}</Link>
                  </td>
                  <td className="code">{c.tax_id}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </main>
    </>
  );
}
