import Link from "next/link";
import { type Company, type Person, read } from "../../../../../lib/api";
import { amount, day, moment, reason, REJECTIONS, STATES } from "../../../../../lib/invoices";
import { change, duration, monthName, type Verification } from "../../../../../lib/months";
import { Bar } from "../../../../bar";
import { Export, Sign } from "./actions";

export default async function VerificationPage({ params }: { params: Promise<{ societe: string; mois: string }> }) {
  const { societe, mois } = await params;
  const base = `/v1/companies/${encodeURIComponent(societe)}`;
  const path = `${base}/months/${encodeURIComponent(mois)}`;
  const [person, company, v] = await Promise.all([read<Person>("/v1/session"), read<Company>(base), read<Verification>(`${path}/verification`)]);
  const invoice = (id: string) => `/societes/${company.id}/factures/${id}`;
  const signature = v.signatures.find((s) => !s.voided_at);
  const past = v.signatures.filter((s) => s.voided_at);
  const sum = (of: "net" | "vat" | "stamp" | "total") => amount(v.invoices.reduce((total, i) => total + i[of], 0));
  const left = v.sample.filter((s) => !s.checked).length;
  const blocked = [
    !v.over && "Le mois n’est pas terminé.",
    v.over && v.entries === 0 && "Ce mois ne contient aucune écriture.",
    v.open.length > 0 && `${v.open.length} facture(s) restent à traiter.`,
    left > 0 && `${left} facture(s) du contrôle au hasard restent à comparer.`,
    !v.agrees && "Les totaux ne concordent pas. Ne signez pas et signalez ce problème.",
  ].filter((x) => x !== false);
  return (
    <>
      <Bar person={person} />
      <main className="page wide month">
        <p>
          <Link href={`/societes/${company.id}/mois`}>← Fin de mois</Link> · <Link href={`/societes/${company.id}`}>{company.name}</Link>
        </p>
        <h1>
          Vérification finale, {monthName(v.month)} <span className={signature ? "state ready" : "state held"}>{signature ? "Signé" : "Non signé"}</span>
        </h1>

        <h2>1. Factures à traiter</h2>
        {v.open.length === 0 ? (
          <p>Aucune. Toutes les factures reçues pour ce mois sont approuvées, rejetées ou écartées comme doublons.</p>
        ) : (
          <>
            <p className="notice">
              {signature
                ? "Ces factures sont arrivées ou ont été rouvertes après la signature. En approuver une dans ce mois annulera la signature."
                : "Ces factures empêchent la signature. Une facture sans date certaine peut appartenir à ce mois."}
            </p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Facture</th>
                    <th scope="col">État</th>
                    <th scope="col">Date</th>
                    <th scope="col" className="number">Total (TND)</th>
                  </tr>
                </thead>
                <tbody>
                  {v.open.map((i) => (
                    <tr key={i.id}>
                      <td>
                        <Link href={invoice(i.id)}>{i.supplier_name ?? "Fournisseur à vérifier"}</Link>
                        <small>{[i.invoice_number, i.file_name].filter(Boolean).join(" · ")}</small>
                      </td>
                      <td>
                        <span className={`state ${i.state}`}>{STATES[i.state]}</span>
                        {i.state === "held" && i.reasons.map((r) => <small key={r}>{reason(r)}</small>)}
                      </td>
                      <td>{day(i.invoice_date)}</td>
                      <td className="number">{amount(i.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}

        <h2>2. Doutes résolus par une personne</h2>
        {v.resolved.length === 0 ? (
          <p>Aucun : les factures approuvées ont été gardées telles que lues.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Facture</th>
                  <th scope="col">Décision</th>
                  <th scope="col">Par</th>
                </tr>
              </thead>
              <tbody>
                {v.resolved.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link href={invoice(r.id)}>{r.supplier_name}</Link>
                      <small>{r.invoice_number}</small>
                    </td>
                    <td>
                      {Object.entries(r.changes).map(([field, c]) => (
                        <span key={field} className="line">
                          {change(field, c)}
                        </span>
                      ))}
                      {r.confirmed.map((c) => (
                        <span key={c} className="line">
                          Confirmé : {reason(c)}
                        </span>
                      ))}
                      {Object.keys(r.changes).length + r.confirmed.length === 0 && "Valeurs vérifiées, sans changement."}
                    </td>
                    <td>
                      {r.by}
                      <small>{moment(r.at)}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h2>3. Factures écartées et approbations annulées</h2>
        {v.aside.length + v.reversed.length === 0 ? (
          <p>Aucune.</p>
        ) : (
          <ul>
            {v.aside.map((a) => (
              <li key={a.id}>
                <Link href={invoice(a.id)}>{a.file_name}</Link>, {a.invoice_date ? day(a.invoice_date) : "sans date certaine"} :{" "}
                {a.state === "duplicate" ? `doublon de ${a.duplicate_of_name}` : `rejetée. ${REJECTIONS[a.rejected_for ?? "other"]}. ${a.reject_note ?? ""}`}
              </li>
            ))}
            {v.reversed.map((r) => (
              <li key={`${r.invoice_id} ${r.at}`}>
                <Link href={invoice(r.invoice_id)}>{r.label}</Link> : approbation annulée par {r.by}, le {moment(r.at)}. Raison : {r.reason}
              </li>
            ))}
          </ul>
        )}

        <h2>4. Totaux</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Compte</th>
                <th scope="col">Libellé</th>
                <th scope="col" className="number">Débit</th>
                <th scope="col" className="number">Crédit</th>
              </tr>
            </thead>
            <tbody>
              {v.accounts.map((a) => (
                <tr key={a.code}>
                  <th scope="row">{a.code}</th>
                  <td>{a.label}</td>
                  <td className="number">{amount(a.debit)}</td>
                  <td className="number">{amount(a.credit)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row" colSpan={2}>
                  Total, {v.entries} écriture(s)
                </th>
                <td className="number">{amount(v.accounts.reduce((t, a) => t + a.debit, 0))}</td>
                <td className="number">{amount(v.accounts.reduce((t, a) => t + a.credit, 0))}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        <p className={v.agrees ? "good" : "notice"}>
          {v.agrees ? "✓ Débits et crédits sont égaux, et le compte 401 correspond exactement au total des factures." : "✕ Les totaux ne concordent pas."}
        </p>
        <details>
          <summary>Les {v.invoices.length} factures comptabilisées</summary>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Facture</th>
                  <th scope="col">Date</th>
                  <th scope="col" className="number">HT</th>
                  <th scope="col" className="number">TVA</th>
                  <th scope="col" className="number">Timbre</th>
                  <th scope="col" className="number">TTC</th>
                  <th scope="col">Approuvée par</th>
                </tr>
              </thead>
              <tbody>
                {v.invoices.map((i) => (
                  <tr key={i.id}>
                    <td>
                      <Link href={invoice(i.id)}>{i.supplier_name}</Link>
                      <small>{i.invoice_number}</small>
                    </td>
                    <td>{day(i.invoice_date)}</td>
                    <td className="number">{amount(i.net)}</td>
                    <td className="number">{amount(i.vat)}</td>
                    <td className="number">{amount(i.stamp)}</td>
                    <td className="number">{amount(i.total)}</td>
                    <td>
                      {i.approved_by}
                      <small>{moment(i.approved_at)}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th scope="row" colSpan={2}>
                    Total
                  </th>
                  <td className="number">{sum("net")}</td>
                  <td className="number">{sum("vat")}</td>
                  <td className="number">{sum("stamp")}</td>
                  <td className="number">{sum("total")}</td>
                  <td />
                </tr>
              </tfoot>
            </table>
          </div>
        </details>
        <p className="empty">Temps passé à revoir les factures de ce mois : {duration(v.review_seconds)}.</p>

        <h2>5. Contrôle au hasard</h2>
        {v.sample.length === 0 ? (
          <p>Aucune facture à contrôler.</p>
        ) : (
          <>
            <p>La plateforme a tiré ces factures au hasard. Comparez chaque page avec son écriture avant de signer. Si un chiffre du mois change, le tirage change aussi.</p>
            <ul className="sample">
              {v.sample.map((s) => (
                <li key={s.id}>
                  <Link href={v.may_sign && !signature ? `${invoice(s.id)}?controle=${v.month}` : invoice(s.id)}>
                    {s.supplier_name}, {s.invoice_number}
                  </Link>{" "}
                  · {amount(s.total)} TND · {s.checked ? <span className="good">✓ Conforme</span> : signature ? "" : <strong>À comparer</strong>}
                </li>
              ))}
            </ul>
          </>
        )}

        <h2>6. Signature</h2>
        {signature ? (
          <p>
            <strong>
              Signé par {signature.by}, le {moment(signature.at)}.
            </strong>{" "}
            Toute nouvelle écriture dans ce mois annulera cette signature.
          </p>
        ) : !v.may_sign ? (
          <p>Seul un responsable ou un collaborateur confirmé peut signer.</p>
        ) : blocked.length > 0 ? (
          <>
            <p>La signature n’est pas encore possible :</p>
            <ul className="reasons">
              {blocked.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          </>
        ) : (
          <Sign key={v.snapshot} path={path} snapshot={v.snapshot} month={monthName(v.month)} />
        )}
        {past.map((s) => (
          <p key={s.at} className="notice">
            Signature de {s.by} du {moment(s.at)} annulée le {moment(s.voided_at ?? "")} par une nouvelle écriture : {s.voided_by}.
          </p>
        ))}

        <h2>7. Export vers le logiciel comptable</h2>
        {v.may_sign && signature && v.to_export > 0 && <Export path={path} entries={v.to_export} />}
        {!signature && <p>Un mois s’exporte une fois signé. {v.to_export} écriture(s) attendent.</p>}
        {signature && v.to_export === 0 && <p>Toutes les écritures de ce mois sont exportées.</p>}
        {v.batches.length > 0 && (
          <ul>
            {v.batches.map((b) => (
              <li key={b.batch}>
                {v.may_sign ? <a href={`${path}/exports/${b.batch}`}>Télécharger le lot {b.batch} (CSV)</a> : `Lot ${b.batch}`} · {b.entries} écriture(s) · {b.by}, le{" "}
                {moment(b.at)}
              </li>
            ))}
          </ul>
        )}
      </main>
    </>
  );
}
