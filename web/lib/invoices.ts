export type Step = "waiting" | "running" | "done" | "failed";
export type Invoice = {
  id: string;
  file_name: string;
  received_at: string;
  state: "received" | "reading" | "held" | "ready" | "approved" | "exported" | "rejected" | "duplicate";
  reasons: string[];
  version: number;
  supplier_tax_id: string | null;
  supplier_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  net: number | null;
  vat: number | null;
  stamp: number | null;
  total: number | null;
  rejected_for: string | null;
  reject_note: string | null;
  duplicate_of: string | null;
  duplicate_of_name: string | null;
  steps: Partial<Record<"open" | "read_a" | "read_b" | "interpret" | "check", Step>> | null;
};
export type InboxRow = Pick<
  Invoice,
  "id" | "file_name" | "received_at" | "state" | "reasons" | "supplier_tax_id" | "supplier_name" | "invoice_number" | "invoice_date" | "total"
> & { company_id: string; company_name: string };
export type Account = { code: string; label: string };
export type Reading = { value: unknown; seen: string | null; page: number | null; box: [number, number, number, number] | null };
export type Field = { field: string; a: Reading | null; b: Reading | null; agreed: boolean };
/** What the review form starts with. Null: a person must fill it in. */
export type Form = {
  supplier_tax_id: string | null;
  buyer_tax_id: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  vat_lines: { rate: string; base: number | null; vat: number | null }[];
  stamp: number | null;
  total: number | null;
  account: string | null;
  deductible?: boolean;
  always?: boolean;
  new_supplier?: { name: string; withholding_kind: string | null } | null;
};
export type InvoiceDetail = Invoice & {
  pages: { page: number; width: number; height: number }[];
  fields: Field[];
  form: Form;
  account: string | null;
  account_from: "person" | "history" | "nature" | null;
  words: string | null;
  proposal: Proposal | null;
  review: { by: string; at: string; changes: Record<string, { read: unknown; kept: unknown }>; confirmed: string[] } | null;
  approval: { by: string; at: string } | null;
  reversals: { by: string; at: string; reason: string | null }[]; // approvals that were undone
  month_signed: { by: string; at: string } | null;
};
export type Rule = { code: string; value: number; start: string; source: string };
export type Proposal = {
  lines: { account: string; label: string | null; debit: number; credit: number }[];
  withholding: { decided_by: "person" } | { decided_by: "rule"; amount: number; base: number; paid_on: string };
  reasons: { account: { from: string; words: string | null; past: number }; rules: Rule[] };
};

export const STATES: Record<Invoice["state"], string> = {
  received: "Reçue",
  reading: "Lecture en cours",
  held: "À vérifier",
  ready: "Prête à revoir",
  approved: "Approuvée",
  exported: "Exportée",
  rejected: "Rejetée",
  duplicate: "Doublon",
};

export const REASONS: Record<string, string> = {
  unreadable: "Document illisible : demandez une nouvelle photo ou un nouveau scan.",
  several_pages: "Le fichier contient plusieurs pages : envoyez une facture d’une page par fichier.",
  processing_failed: "Le traitement a échoué plusieurs fois : relancez la lecture.",
  readers_disagree: "Les deux lectures diffèrent, ou l’une manque.",
  no_evidence: "Une valeur n’a pas pu être située sur la page.",
  total_mismatch: "Le total ne correspond pas à la somme des montants.",
  vat_mismatch: "La TVA ne correspond pas au taux applicable à la date de la facture.",
  stamp_mismatch: "Le droit de timbre ne correspond pas au montant attendu.",
  amounts_missing: "Un montant n’est pas lisible avec certitude.",
  number_missing: "Le numéro de facture n’est pas lisible avec certitude.",
  date_missing: "La date de facture n’est pas lisible avec certitude.",
  supplier_tax_id_format: "Le matricule fiscal du fournisseur est absent ou invalide.",
  buyer_missing: "Le matricule fiscal du client n’est pas lisible avec certitude.",
  wrong_company: "La facture est adressée à une autre société.",
  duplicate: "Une facture du même fournisseur porte déjà ce numéro.",
  future_date: "La date de facture est dans le futur.",
  cash_limit: "Paiement en espèces au-delà de la limite : la déduction est menacée.",
  unsupported_tax: "La facture contient une taxe que cette version ne traite pas (FODEC, par exemple).",
  rule_missing: "Aucun taux validé n’existe pour cette facture à cette date.",
  new_supplier: "Fournisseur inconnu pour cette société : aucun compte n’est proposé.",
  unusual_amount: "Montant inhabituel pour ce fournisseur.",
  interpreter_down: "Le service qui interprète les descriptions n’a pas répondu ou n’est pas configuré : une personne doit choisir le compte. Vous pouvez aussi relancer la lecture.",
  original_rejected: "Cette facture était écartée comme copie d’une autre, qui a été rejetée : vérifiez si c’est la bonne.",
  not_duplicate: "Une personne a indiqué que ce n’est pas un doublon.",
  set_aside: "Remise en attente par une personne.",
  reopened: "Rejet annulé par une personne.",
  entry_reversed: "L’approbation a été annulée. Corrigez les valeurs, puis approuvez à nouveau, ou rejetez la facture.",
  nature_unclear: "La nature de l’achat n’est pas claire : aucun compte n’est proposé.",
};

export const REJECTIONS: Record<string, string> = {
  supplier_error: "Erreur du fournisseur : facture corrigée à demander",
  wrong_company: "Adressée à une autre société",
  duplicate: "Déjà comptabilisée",
  unreadable: "Illisible : nouvelle photo à demander",
  not_an_invoice: "Ce n’est pas une facture d’achat",
  other: "Autre raison",
};

/** Withholding kinds that a person may give to a new supplier. */
export const KINDS: Record<string, string> = {
  supplier_20: "Biens et services, fournisseur imposé à 20 %",
  supplier_10: "Biens et services, fournisseur imposé à 10 %",
  supplier_other: "Biens et services, autre fournisseur",
  rent: "Loyers",
  fees_3: "Honoraires, taux réduit",
  fees_10: "Honoraires",
};

const RULES: Record<string, string> = {
  "vat.standard": "TVA, taux normal",
  "vat.reduced_13": "TVA, taux réduit",
  "vat.reduced_7": "TVA, taux réduit",
  "vat.lawyer": "TVA des avocats",
  "stamp.invoice": "Droit de timbre sur les factures",
  "wht.threshold": "Retenue à la source : seuil pour les biens et services",
  "wht.supplier_20": "Retenue à la source : fournisseur soumis à l’impôt de 20 %",
  "wht.supplier_10": "Retenue à la source : fournisseur soumis à l’impôt de 10 %",
  "wht.supplier_other": "Retenue à la source : autre fournisseur",
  "wht.rent": "Retenue à la source : loyers",
  "wht.fees_3": "Retenue à la source : honoraires, taux réduit",
  "wht.fees_10": "Retenue à la source : honoraires",
};
const IN_MILLIMES = ["stamp.invoice", "wht.threshold"];

export const ruleName = (r: Rule) => RULES[r.code] ?? r.code;

/** A rate is stored in hundredths of a percent, so 1900 is "19 %" and 50 is "0,5 %". */
export function ruleValue(r: Rule): string {
  if (IN_MILLIMES.includes(r.code)) return `${amount(r.value)} TND`;
  const part = String(r.value % 100).padStart(2, "0").replace(/0+$/, "");
  return `${Math.trunc(r.value / 100)}${part && `,${part}`} %`;
}

export const reason = (code: string) => REASONS[code] ?? code;

/** Whole millimes to "2 381,000". No decimal number is ever used. */
export function amount(millimes: number | null): string {
  if (millimes === null) return "";
  const whole = String(Math.trunc(millimes / 1000)).replace(/\B(?=(\d{3})+$)/g, "\u202f");
  return `${whole},${String(millimes % 1000).padStart(3, "0")}`;
}

/** The way a value read on the page is written on screen. */
export function shown(field: string, value: unknown): string {
  if (["net", "stamp", "total", "fodec"].includes(field)) return amount(Number(value));
  if (field === "vat")
    return Object.entries(JSON.parse(String(value)) as Record<string, number>)
      .map(([rate, vat]) => `${amount(vat)} (${rate} %)`)
      .join(" + ");
  return field === "invoice_date" ? day(String(value)) : String(value);
}

/** Date and time in Tunisia. */
export const moment = (iso: string) => new Date(iso).toLocaleString("fr-FR", { timeZone: "Africa/Tunis", dateStyle: "short", timeStyle: "short" });

export const day = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");
