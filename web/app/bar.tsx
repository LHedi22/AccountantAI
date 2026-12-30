import Link from "next/link";
import type { Person } from "../lib/api";
import { SignOut } from "./sign-out";

const ROLES: Record<Person["role"], string> = { owner: "Responsable", senior: "Confirmé", assistant: "Assistant" };

export function Bar({ person }: { person: Person }) {
  return (
    <header className="bar">
      <Link href="/">
        <strong>AccountantAI</strong>
      </Link>
      <nav>
        <Link href="/">Tableau de bord</Link>
        <Link href="/a-revoir">À revoir</Link>
      </nav>
      <span className="who">
        {person.full_name} · {ROLES[person.role]}
      </span>
      <SignOut />
    </header>
  );
}
