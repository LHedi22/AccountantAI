import { amount, day, type Invoice } from "./invoices";

export type MonthRow = { month: string; entries: number; open: number; signed_by: string | null; signed_at: string | null; to_export: number };
export type Verification = {
  month: string;
  snapshot: string; // what is signed: it changes with any figure on the page
  may_sign: boolean;
  over: boolean;
  open: Pick<Invoice, "id" | "file_name" | "state" | "reasons" | "supplier_name" | "invoice_number" | "invoice_date" | "total">[];
  invoices: {
    id: string;
    file_name: string;
    supplier_name: string | null;
    invoice_number: string;
    invoice_date: string;
    net: number;
    vat: number;
    stamp: number;
    total: number;
    approved_by: string;
    approved_at: string;
  }[];
  resolved: {
    id: string;
    supplier_name: string | null;
    invoice_number: string;
    by: string;
    at: string;
    changes: Record<string, { read: unknown; kept: unknown }>;
    confirmed: string[];
  }[];
  aside: Pick<Invoice, "id" | "file_name" | "state" | "invoice_date" | "rejected_for" | "reject_note" | "duplicate_of_name">[];
  reversed: { invoice_id: string; label: string; by: string; at: string; reason: string | null }[];
  accounts: { code: string; label: string; debit: number; credit: number }[];
  entries: number;
  agrees: boolean;
  review_seconds: number;
  sample: { id: string; supplier_name: string | null; invoice_number: string; total: number; checked: boolean }[];
  signatures: { by: string; at: string; voided_at: string | null; voided_by: string | null }[];
  batches: { batch: number; entries: number; by: string; at: string }[];
  to_export: number;
};

const MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];

/** "2026-12" to "décembre 2026". */
export function monthName(month: string): string {
  const [year, number] = month.split("-");
  return `${MONTHS[Number(number) - 1]} ${year}`;
}

const FIELDS: Record<string, string> = {
  supplier_tax_id: "Matricule du fournisseur",
  buyer_tax_id: "Matricule du client",
  invoice_number: "Numéro",
  invoice_date: "Date",
  vat_lines: "Montants par taux",
  stamp: "Droit de timbre",
  total: "Total TTC",
  account: "Compte",
  deductible: "TVA déductible",
};

function value(field: string, x: unknown): string {
  if (x === null || x === undefined || (Array.isArray(x) && x.length === 0)) return "vide";
  if (field === "stamp" || field === "total") return amount(Number(x));
  if (field === "invoice_date") return day(String(x));
  if (field === "deductible") return x ? "oui" : "non";
  if (field === "vat_lines")
    return (x as { rate: string; base: number | null; vat: number | null }[])
      .map((l) => `${l.rate} % : ${amount(l.base) || "vide"} HT, ${amount(l.vat) || "vide"} TVA`)
      .join(" + ");
  return String(x);
}

/** One change that a person made: "Compte : 607 → 606". */
export const change = (field: string, c: { read: unknown; kept: unknown }) => `${FIELDS[field] ?? field} : ${value(field, c.read)} → ${value(field, c.kept)}`;

export function duration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return minutes ? `${minutes} min ${seconds % 60} s` : `${seconds} s`;
}
