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
  duplicate_of: string | null;
  duplicate_of_name: string | null;
  steps: Partial<Record<"open" | "read_a" | "read_b" | "interpret" | "check", Step>> | null;
};
export type Reading = { value: unknown; seen: string | null };
export type InvoiceDetail = Invoice & {
  fields: { field: string; a: Reading | null; b: Reading | null; agreed: boolean }[];
  account: string | null;
  account_from: "history" | "nature" | null;
  words: string | null;
  proposal: Proposal | null;
};
export type Rule = { code: string; value: number; start: string; source: string };
export type Proposal = {
  lines: { account: string; label: string | null; debit: number; credit: number }[];
  withholding: { decided_by: "person" } | { decided_by: "rule"; amount: number; base: number; paid_on: string };
  reasons: { account: { past: number }; rules: Rule[] };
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
  nature_unclear: "La nature de l’achat n’est pas claire : aucun compte n’est proposé.",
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

export const day = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");
