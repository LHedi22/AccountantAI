import Link from "next/link";

export function CompanyTabs({ company, here }: { company: string; here: "factures" | "mois" }) {
  return (
    <nav className="tabs" aria-label="Société">
      <Link href={`/societes/${company}`} aria-current={here === "factures" ? "page" : undefined}>
        Factures
      </Link>
      <Link href={`/societes/${company}/mois`} aria-current={here === "mois" ? "page" : undefined}>
        Fin de mois
      </Link>
    </nav>
  );
}
