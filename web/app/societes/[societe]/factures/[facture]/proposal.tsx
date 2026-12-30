import { amount, day, type Proposal, ruleName, ruleValue } from "../../../../../lib/invoices";

/** The suggested or posted entry, the withholding tax to expect, and every dated rule behind them. */
export function ProposedEntry({ proposal, posted, stale }: { proposal: Proposal; posted: boolean; stale: boolean }) {
  const { lines, withholding, reasons } = proposal;
  return (
    <section className={stale ? "stale" : undefined}>
      <h2>{posted ? "Écriture comptabilisée" : "Écriture proposée"}</h2>
      {stale && <p className="notice">Vous avez modifié des valeurs : cette écriture n’est plus à jour. Vérifiez les valeurs pour la recalculer.</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Compte</th>
              <th scope="col">Libellé</th>
              <th scope="col" className="number">
                Débit
              </th>
              <th scope="col" className="number">
                Crédit
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.account}>
                <th scope="row">{l.account}</th>
                <td>{l.label}</td>
                <td className="number">{l.debit > 0 && amount(l.debit)}</td>
                <td className="number">{l.credit > 0 && amount(l.credit)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3>Retenue à la source au paiement</h3>
      {withholding.decided_by === "person" ? (
        <p>À décider par une personne : le taux qui s’applique à ce fournisseur n’est pas enregistré.</p>
      ) : withholding.amount > 0 ? (
        <p>
          <strong>{amount(withholding.amount)} TND</strong> sur {amount(withholding.base)} TND (TVA comprise, hors timbre), si la facture est payée en
          entier le {day(withholding.paid_on)}.
        </p>
      ) : (
        <p>Aucune si cette facture est payée seule, car elle est sous le seuil. Vérifiez si vous payez plusieurs factures ensemble.</p>
      )}
      <details>
        <summary>Règles utilisées</summary>
        <ul>
          {reasons.rules.map((r) => (
            <li key={r.code}>
              {ruleName(r)} : {ruleValue(r)}, depuis le {day(r.start)}. Source : {r.source}
            </li>
          ))}
        </ul>
        <p>Taux de démonstration : un professionnel doit les confirmer avant tout usage réel.</p>
      </details>
    </section>
  );
}
