import Link from "next/link";
import { type BoardRow, type Person, read } from "../lib/api";
import { Bar } from "./bar";

export default async function Board() {
  const [person, companies] = await Promise.all([read<Person>("/v1/session"), read<BoardRow[]>("/v1/board")]);
  return (
    <>
      <Bar person={person} />
      <main className="page wide">
        <h1>Vos sociétés</h1>
        {companies.length === 0 ? (
          <p>Aucune société ne vous est attribuée. Demandez l’accès au responsable du cabinet.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Société</th>
                  <th scope="col" className="number">Reçues</th>
                  <th scope="col" className="number">En lecture</th>
                  <th scope="col" className="number">À vérifier</th>
                  <th scope="col" className="number">Prêtes à revoir</th>
                  <th scope="col" className="number">Approuvées</th>
                  <th scope="col" className="number">Rejets et doublons</th>
                  <th scope="col">Dernier mois signé</th>
                </tr>
              </thead>
              <tbody>
                {companies.map((c) => {
                  const count = (...states: (keyof BoardRow["states"])[]) => states.reduce((sum, s) => sum + (c.states[s] ?? 0), 0);
                  const held = count("held");
                  const ready = count("ready");
                  return (
                    <tr key={c.id}>
                      <td>
                        <Link href={`/societes/${c.id}`}>{c.name}</Link>
                        <small className="code">{c.tax_id}</small>
                      </td>
                      <td className="number">{Object.values(c.states).reduce((a, b) => a + b, 0)}</td>
                      <td className="number">{count("received", "reading")}</td>
                      <td className="number">{held ? <Link href={`/a-revoir?societe=${c.id}`}>{held}</Link> : 0}</td>
                      <td className="number">{ready ? <Link href={`/a-revoir?societe=${c.id}`}>{ready}</Link> : 0}</td>
                      <td className="number">{count("approved", "exported")}</td>
                      <td className="number">{count("rejected", "duplicate")}</td>
                      <td>
                        <Link href={`/societes/${c.id}/mois`}>{c.signed_until ? c.signed_until.slice(0, 7).split("-").reverse().join("/") : "Aucun"}</Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </>
  );
}
