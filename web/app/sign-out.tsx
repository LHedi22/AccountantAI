"use client";

import { useState } from "react";

export function SignOut() {
  const [failed, setFailed] = useState(false);

  async function signOut() {
    const answer = await fetch("/v1/session", { method: "DELETE" }).catch(() => null);
    if (answer?.ok) window.location.assign("/connexion");
    else setFailed(true);
  }

  return (
    <>
      {failed && <span role="alert">Échec, vous êtes toujours connecté.</span>}
      <button type="button" className="quiet" onClick={signOut}>
        Se déconnecter
      </button>
    </>
  );
}
