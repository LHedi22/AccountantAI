"use client";

import { type ReactNode, useState } from "react";
import { type Account, amount, day, type Field, type InvoiceDetail, KINDS, reason, shown } from "../../../../../lib/invoices";

type Row = { rate: string; base: string; vat: string };
type Values = {
  supplier_tax_id: string;
  buyer_tax_id: string;
  invoice_number: string;
  invoice_date: string;
  vat_lines: Row[];
  stamp: string;
  total: string;
  account: string;
  deductible: boolean | null; // null: the person must choose
  always: boolean;
  supplier_name: string;
  withholding_kind: string;
};

/** Dates are typed as text, because a browser's own date box may show the month before the day. */
function iso(text: string): string {
  const [, d = "", m = "", y] = /^\s*(\d{1,2})[/. -](\d{1,2})[/. -](\d{4})\s*$/.exec(text) ?? [];
  return y ? `${y}-${m.padStart(2, "0")}-${d.padStart(2, "0")}` : "";
}

const EMPTY: Row = { rate: "", base: "", vat: "" };
const PROBLEMS: Record<string, string> = {
  amount: "Écrivez le montant avec trois décimales, par exemple 2 381,000.",
  account: "Choisissez un compte.",
  date: "Écrivez une date qui existe, sous la forme JJ/MM/AAAA.",
};

function start(invoice: InvoiceDetail): Values {
  const f = invoice.form;
  return {
    supplier_tax_id: f.supplier_tax_id ?? "",
    buyer_tax_id: f.buyer_tax_id ?? "",
    invoice_number: f.invoice_number ?? "",
    invoice_date: day(f.invoice_date),
    vat_lines: f.vat_lines.length ? f.vat_lines.map((l) => ({ rate: l.rate, base: amount(l.base), vat: amount(l.vat) })) : [EMPTY],
    stamp: amount(f.stamp),
    total: amount(f.total),
    account: f.account ?? "",
    deductible: f.deductible ?? (invoice.reasons.includes("cash_limit") ? null : true),
    always: f.always ?? false,
    supplier_name: f.new_supplier?.name ?? "",
    withholding_kind: f.new_supplier?.withholding_kind ?? "",
  };
}

/** Under a field: both readings when they do not agree. A person picks one or types the value. */
function Readings({ field, onUse }: { field: Field | undefined; onUse?: (value: string) => void }) {
  if (!field) return null;
  if (field.agreed) return <small className="good">✓ Deux lectures identiques</small>;
  return (
    <small className="doubt">
      {(["a", "b"] as const).map((r) => {
        const seen = field[r];
        const name = `Lecture ${r.toUpperCase()}`;
        if (!seen) return <span key={r}>{name} : rien</span>;
        if (seen.value === null) return <span key={r}>{`${name} : « ${seen.seen} », incertain`}</span>;
        const text = shown(field.field, seen.value);
        return (
          <span key={r}>
            {name} : {text}{" "}
            {onUse && (
              <button type="button" className="use" onClick={() => onUse(text)}>
                Utiliser
              </button>
            )}
          </span>
        );
      })}
    </small>
  );
}

export function ReviewForm({ path, invoice, accounts, onActive, onDirty, onSaved, onConflict }: {
  path: string;
  invoice: InvoiceDetail;
  accounts: Account[];
  onActive: (field: string | null) => void;
  onDirty: (dirty: boolean) => void;
  onSaved: () => void;
  onConflict: () => void;
}) {
  const [first] = useState(() => start(invoice));
  const [values, setValues] = useState(first);
  const [wrong, setWrong] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState<string[]>([]); // reasons that stop the invoice
  const [warned, setWarned] = useState<string[]>(() => [...new Set([...invoice.reasons, ...(invoice.review?.confirmed ?? [])])]);
  const [confirmed, setConfirmed] = useState<string[]>(invoice.review?.confirmed ?? []);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const field = (name: string) => invoice.fields.find((f) => f.field === name);
  const isNew = warned.includes("new_supplier");
  const toConfirm = ["unusual_amount", "cash_limit"].filter((w) => warned.includes(w));
  const usual = invoice.account_from === "history" || invoice.account_from === "person";

  function change(part: Partial<Values>) {
    const after = { ...values, ...part };
    setValues(after);
    onDirty(JSON.stringify(after) !== JSON.stringify(first));
  }
  const changeRow = (n: number, part: Partial<Row>) => change({ vat_lines: values.vat_lines.map((l, i) => (i === n ? { ...l, ...part } : l)) });

  async function check() {
    setBusy(true);
    setWrong({});
    setFailed([]);
    setMessage("");
    const { supplier_name, withholding_kind, ...body } = values;
    const answer = await fetch(path, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...body,
        invoice_date: iso(values.invoice_date),
        version: invoice.version,
        confirmed: confirmed.filter((w) => toConfirm.includes(w)),
        new_supplier: isNew && supplier_name.trim() ? { name: supplier_name, withholding_kind: withholding_kind || null } : null,
      }),
    }).catch(() => null);
    setBusy(false);
    if (answer?.ok) return onSaved();
    if (answer?.status === 409) return onConflict();
    if (answer?.status === 401) return window.location.assign("/connexion");
    const found = answer?.status === 422 ? await answer.json().catch(() => null) : null;
    if (found?.error === "invalid_values") {
      setWrong(found.fields);
      setMessage("Certaines valeurs ne sont pas utilisables. Elles sont signalées ci-dessus.");
    } else if (found?.error === "checks_failed") {
      setFailed(found.reasons);
      setWarned(found.to_confirm);
      const left = (found.to_confirm as string[]).filter((w) => (w === "new_supplier" ? !supplier_name.trim() : !confirmed.includes(w)));
      setMessage(found.reasons.length ? "La facture reste à vérifier :" : left.length ? "Confirmez les points signalés, puis vérifiez à nouveau." : "");
    } else if (found?.fields?.includes("invoice_date")) {
      setWrong({ invoice_date: "date" });
      setMessage("La date n’est pas utilisable.");
    } else setMessage(found ? "Une valeur est vide ou trop longue." : "Le service ne répond pas. Rien n’a été enregistré.");
  }

  /** One labelled field. Its place on the page is shown while it has the focus. */
  const line = (id: string, label: string, source: string | null, control: ReactNode, below?: ReactNode) => (
    <div className={wrong[id] ? "field wrong" : "field"} onFocus={() => onActive(source)}>
      <label htmlFor={id}>{label}</label>
      <div>
        {control}
        {wrong[id] && <small className="notice">{PROBLEMS[wrong[id]]}</small>}
        {below}
      </div>
    </div>
  );
  const input = (id: "supplier_tax_id" | "buyer_tax_id" | "invoice_number" | "invoice_date" | "stamp" | "total", label: string, more?: ReactNode) =>
    line(
      id,
      label,
      id,
      <input
        id={id}
        placeholder={id === "invoice_date" ? "JJ/MM/AAAA" : undefined}
        className={id === "stamp" || id === "total" ? "number" : undefined}
        value={values[id]}
        required
        autoComplete="off"
        onChange={(e) => change({ [id]: e.target.value })}
      />,
      <>
        {more}
        <Readings field={field(id)} onUse={(v) => change({ [id]: v })} />
      </>,
    );

  return (
    <form
      id="review"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) void check();
      }}
    >
      <h2>Valeurs</h2>
      {input("supplier_tax_id", "Matricule du fournisseur", invoice.supplier_name && <small>{invoice.supplier_name}</small>)}
      {isNew && (
        <fieldset>
          <legend>Nouveau fournisseur</legend>
          {line(
            "supplier_name",
            "Nom",
            "supplier_name",
            <input id="supplier_name" value={values.supplier_name} required maxLength={200} autoComplete="off" onChange={(e) => change({ supplier_name: e.target.value })} />,
            <Readings field={field("supplier_name") && { ...field("supplier_name")!, agreed: false }} onUse={(v) => change({ supplier_name: v })} />,
          )}
          {line(
            "withholding_kind",
            "Retenue à la source",
            null,
            <select id="withholding_kind" value={values.withholding_kind} onChange={(e) => change({ withholding_kind: e.target.value })}>
              <option value="">À décider au paiement</option>
              {Object.entries(KINDS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>,
          )}
        </fieldset>
      )}
      {input("buyer_tax_id", "Matricule du client")}
      {input("invoice_number", "Numéro")}
      {input("invoice_date", "Date")}
      <div className="field">
        <span className="label">Montants par taux</span>
        <div>
          {values.vat_lines.map((l, n) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity of their own
            <div className="rates" key={n}>
              <label>
                TVA %
                <select value={l.rate} required onFocus={() => onActive("vat")} onChange={(e) => changeRow(n, { rate: e.target.value })}>
                  <option value="" />
                  {["19", "13", "7", ...(l.rate === "0" ? ["0"] : [])].map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
              </label>
              <label>
                Montant HT
                <input className="number" value={l.base} required autoComplete="off" onFocus={() => onActive("net")} onChange={(e) => changeRow(n, { base: e.target.value })} />
              </label>
              <label>
                TVA
                <input className="number" value={l.vat} required autoComplete="off" onFocus={() => onActive("vat")} onChange={(e) => changeRow(n, { vat: e.target.value })} />
              </label>
              {values.vat_lines.length > 1 && (
                <button type="button" className="quiet" aria-label={`Supprimer le taux ${l.rate}`} onClick={() => change({ vat_lines: values.vat_lines.filter((_, i) => i !== n) })}>
                  ✕
                </button>
              )}
              {(wrong[`vat_lines.${n}.base`] || wrong[`vat_lines.${n}.vat`]) && <small className="notice">{PROBLEMS.amount}</small>}
            </div>
          ))}
          <button type="button" className="use" onClick={() => change({ vat_lines: [...values.vat_lines, EMPTY] })}>
            Ajouter un taux
          </button>
          {(["net", "vat"] as const)
            .filter((f) => !field(f)?.agreed)
            .map((f) => (
              <div key={f}>
                <small>{f === "net" ? "Total HT" : "TVA"}</small>
                <Readings field={field(f)} />
              </div>
            ))}
        </div>
      </div>
      {input("stamp", "Droit de timbre")}
      {input("total", "Total TTC")}
      {line(
        "account",
        "Compte de charge",
        "lines",
        <select
          id="account"
          value={values.account}
          required
          onChange={(e) => change({ account: e.target.value, always: usual && e.target.value !== invoice.account })}
        >
          <option value="">Choisir…</option>
          {accounts.map((a) => (
            <option key={a.code} value={a.code}>
              {a.code} · {a.label}
            </option>
          ))}
        </select>,
        <>
          <Words field={field("lines")} />
          <small>{origin(invoice)}</small>
          {values.account !== "" && values.account !== invoice.account && (
            <label className="check">
              <input type="checkbox" checked={values.always} onChange={(e) => change({ always: e.target.checked })} />
              Toujours utiliser ce compte pour ce fournisseur
            </label>
          )}
        </>,
      )}
      <fieldset className="field" onFocus={() => onActive(null)}>
        <legend className="label">TVA déductible</legend>
        <div>
          {[true, false].map((yes) => (
            <label key={String(yes)} className="check">
              <input type="radio" name="deductible" required checked={values.deductible === yes} onChange={() => change({ deductible: yes })} />
              {yes ? "Oui" : "Non, elle s’ajoute à la charge"}
            </label>
          ))}
        </div>
      </fieldset>
      {toConfirm.map((w) => (
        <label key={w} className="check warning">
          <input
            type="checkbox"
            required
            checked={confirmed.includes(w)}
            onFocus={() => onActive(w === "cash_limit" ? "paid_in_cash" : "net")}
            onChange={(e) => {
              setConfirmed(e.target.checked ? [...confirmed, w] : confirmed.filter((x) => x !== w));
              onDirty(true);
            }}
          />
          {reason(w)} J’ai vérifié et je confirme.
        </label>
      ))}
      <div role="alert" className="answer">
        {message && <p className="notice">{message}</p>}
        {failed.length > 0 && (
          <>
            <ul>
              {failed.map((r) => (
                <li key={r}>{reason(r)}</li>
              ))}
            </ul>
            <p>Corrigez la valeur si elle a été mal lue. Si la facture elle-même est fausse, rejetez-la.</p>
          </>
        )}
      </div>
      <button type="submit" className={invoice.state === "ready" ? "quiet" : undefined} disabled={busy}>
        {busy ? "Vérification…" : "Vérifier ces valeurs"} <kbd>Entrée</kbd>
      </button>
    </form>
  );
}

/** The descriptions printed on the invoice, which say what was bought. */
function Words({ field }: { field: Field | undefined }) {
  const seen = [field?.b, field?.a].find((r) => r?.value);
  if (!seen) return field?.b?.seen || field?.a?.seen ? <small>Sur la facture : « {field.b?.seen ?? field.a?.seen} »</small> : null;
  const rows = JSON.parse(String(seen.value)) as { text: string }[];
  return <small>Sur la facture : {rows.map((r) => `« ${r.text} »`).join(", ")}</small>;
}

function origin(invoice: InvoiceDetail): string {
  if (!invoice.account) return "Aucun compte n’est proposé : à vous de choisir.";
  const why = {
    history: "d’après les achats précédents chez ce fournisseur",
    person: "d’après la consigne donnée pour ce fournisseur",
    nature: `d’après les mots « ${invoice.words} »`,
  };
  return `Compte probable : ${invoice.account}, ${why[invoice.account_from ?? "history"]}.`;
}
