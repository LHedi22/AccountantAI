import { type Company, type Person, read } from "../lib/api";
import { SignOut } from "./sign-out";

const ROLES: Record<Person["role"], string> = { owner: "Responsable", senior: "Confirmé", assistant: "Assistant" };

export default async function Companies() {
  const [person, companies] = await Promise.all([read<Person>("/v1/session"), read<Company[]>("/v1/companies")]);
  return (
    <>
      <header className="bar">
        <strong>AccountantAI</strong>
        <span className="who">
          {person.full_name} · {ROLES[person.role]}
        </span>
        <SignOut />
      </header>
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
                  <td>{c.name}</td>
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
