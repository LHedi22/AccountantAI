"use client";

import { useEffect, useRef, useState } from "react";
import type { Field, InvoiceDetail } from "../../../../../lib/invoices";

type Box = [number, number, number, number];

/** Where the readers saw a field on this page: one frame if they looked at the same place, otherwise two. */
function places(field: Field | undefined, page: number): Box[] {
  const [a, b] = [field?.a, field?.b].flatMap((r) => (r?.box && (r.page ?? 0) === page ? [r.box] : []));
  if (!a) return [];
  if (!b) return [a];
  const apart = a[2] < b[0] || b[2] < a[0] || a[3] < b[1] || b[3] < a[1];
  return apart ? [a, b] : [[Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]];
}

/** The page as the readers saw it, with the place of the chosen field. */
export function Document({ path, invoice, active }: { path: string; invoice: InvoiceDetail; active: string | null }) {
  const [large, setLarge] = useState(false);
  const mark = useRef<HTMLSpanElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const field = invoice.fields.find((f) => f.field === active);

  // Only the picture scrolls. scrollIntoView would also move the form that the person is typing in.
  useEffect(() => {
    const [box, view] = [mark.current?.getBoundingClientRect(), frame.current];
    if (!box || !view) return;
    const around = view.getBoundingClientRect();
    view.scrollBy({ top: box.top - around.top - around.height / 3, left: box.left - around.left - around.width / 3 });
  }, [active, large]);

  if (invoice.pages.length === 0)
    return (
      <div className="paper none">
        <p>{invoice.state === "received" || invoice.state === "reading" ? "La page s’affichera dans un instant." : "Ce fichier ne peut pas être affiché."}</p>
      </div>
    );
  return (
    <div className="paper">
      <p className="tools">
        <span className="empty">{active && !field?.a?.box && !field?.b?.box ? "Cette valeur n’a pas été située sur la page." : invoice.file_name}</span>
        <button type="button" className="quiet" aria-pressed={large} onClick={() => setLarge(!large)}>
          {large ? "Page entière" : "Agrandir"}
        </button>
      </p>
      {/* The page can be scrolled with the arrow keys once it has the focus. */}
      <div className="frame" ref={frame} tabIndex={0} role="group" aria-label="Page de la facture">
        {invoice.pages.map((p) => (
          <div key={p.page} className={large ? "sheet large" : "sheet"}>
            <img src={`${path}/pages/${p.page}`} width={p.width} height={p.height} alt={`Page ${p.page + 1} de ${invoice.file_name}`} />
            {places(field, p.page).map(([x0, y0, x1, y1], n) => (
              <span
                key={`${x0} ${y0}`}
                ref={n === 0 ? mark : undefined}
                className="mark"
                style={{ left: `${x0 / 100 - 0.4}%`, top: `${y0 / 100 - 0.3}%`, width: `${(x1 - x0) / 100 + 0.8}%`, height: `${(y1 - y0) / 100 + 0.6}%` }}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
