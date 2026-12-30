"use client";

import { useState } from "react";

export function ReadAgain({ path, version, back }: { path: string; version: number; back: string }) {
  const [message, setMessage] = useState("");

  async function start() {
    const answer = await fetch(`${path}/read-again`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version }),
    }).catch(() => null);
    if (answer?.ok) window.location.assign(back);
    else setMessage(answer?.status === 409 ? "Cette facture a changé entre-temps. Rechargez la page." : "Échec. Réessayez dans un instant.");
  }

  return (
    <p>
      <button type="button" className="quiet" onClick={start}>
        Relancer la lecture
      </button>{" "}
      <span role="alert">{message}</span>
    </p>
  );
}
