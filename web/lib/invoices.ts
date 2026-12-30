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
  steps: Partial<Record<"open" | "read_a" | "read_b" | "check", Step>> | null;
};
export type Reading = { value: unknown; seen: string | null };
export type InvoiceDetail = Invoice & {
  fields: { field: string; a: Reading | null; b: Reading | null; agreed: boolean }[];
  account: string | null;
  account_from: "history" | "words" | null;
  words: string | null;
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
  nature_unclear: "La nature de l’achat n’est pas claire : aucun compte n’est proposé.",
};

export const reason = (code: string) => REASONS[code] ?? code;

/** Whole millimes to "2 381,000". No decimal number is ever used. */
export function amount(millimes: number | null): string {
  if (millimes === null) return "";
  const whole = String(Math.trunc(millimes / 1000)).replace(/\B(?=(\d{3})+$)/g, "\u202f");
  return `${whole},${String(millimes % 1000).padStart(3, "0")}`;
}

export const day = (iso: string | null) => (iso ? iso.split("-").reverse().join("/") : "");
