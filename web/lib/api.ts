import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import type { Invoice } from "./invoices";

const COOKIE = "accountantai_session";

export type Person = { full_name: string; email: string; role: "owner" | "senior" | "assistant" };
export type Company = { id: string; name: string; tax_id: string };

export type BoardRow = Company & { states: Partial<Record<Invoice["state"], number>>; signed_until: string | null };

/** Reads from the API as the signed-in person. Sends them to the sign-in page if the session has ended. */
export async function read<T>(path: string): Promise<T> {
  const session = (await cookies()).get(COOKIE);
  if (!session) redirect("/connexion");
  const answer = await fetch(`${process.env.API_URL ?? "http://127.0.0.1:8000"}${path}`, {
    headers: { Cookie: `${COOKIE}=${session.value}` },
    cache: "no-store",
  });
  if (answer.status === 401) redirect("/connexion");
  if (answer.status === 403 || answer.status === 404 || answer.status === 422) notFound();
  if (!answer.ok) throw new Error(`API answered ${answer.status} for ${path}`);
  return answer.json() as Promise<T>;
}
