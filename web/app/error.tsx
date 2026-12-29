"use client";

export default function Failure({ reset }: { reset: () => void }) {
  return (
    <main className="page">
      <h1>Service indisponible</h1>
      <p>La page n’a pas pu être chargée. Aucune donnée n’a été modifiée.</p>
      <button type="button" onClick={reset}>
        Réessayer
      </button>
    </main>
  );
}
