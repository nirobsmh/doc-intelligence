"use client";

import Link from "next/link";
import { use, useCallback, useEffect, useState } from "react";
import { api, type DocumentDetail } from "@/lib/api";
import { InvoiceEditor } from "@/components/invoice-editor";
import { ProgressBar, StatusBadge } from "@/components/ui";

export function DocumentView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"preview" | "text" | "history">("preview");

  const load = useCallback(async () => {
    try {
      setDoc(await api.getDocument(id));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);

  // Initial load. The flag drops a late response if the id changes first.
  useEffect(() => {
    let cancelled = false;
    api.getDocument(id).then(
      (d) => !cancelled && setDoc(d),
      (e: Error) => !cancelled && setError(e.message),
    );
    return () => {
      cancelled = true;
    };
  }, [id]);

  const active = doc && (doc.status === "queued" || doc.status === "processing");
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [active, load]);

  if (error) return <div className="rounded-lg bg-red-50 p-3 text-red-800">{error}</div>;
  if (!doc) return <p className="text-slate-500">Loading…</p>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/" className="text-sm text-slate-500 hover:text-slate-800">
          ← Documents
        </Link>
        <h1 className="text-xl font-semibold">{doc.filename}</h1>
        <StatusBadge status={doc.status} />
        <span className="text-sm text-slate-500">
          {doc.file_type.toUpperCase()} · {doc.page_count ?? "?"} page(s) · {doc.invoices.length} invoice(s)
        </span>
        <button
          disabled={!!active}
          onClick={async () => {
            await api.reprocess(doc.id);
            load();
          }}
          className="ml-auto rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          Reprocess
        </button>
      </div>
      {active && <ProgressBar value={doc.progress} />}
      {doc.error && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{doc.error}</div>}

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white">
          <div className="flex gap-1 border-b border-slate-200 p-2">
            {(["preview", "text", "history"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`rounded-md px-3 py-1 text-sm capitalize ${tab === t ? "bg-slate-900 text-white" : "hover:bg-slate-100"}`}
              >
                {t === "text" ? "Extracted text" : t}
              </button>
            ))}
          </div>
          <div className="h-[75vh] overflow-auto">
            {tab === "preview" && <Preview doc={doc} />}
            {tab === "text" &&
              doc.pages.map((p) => (
                <div key={p.page_number} className="border-b border-slate-100 p-3">
                  <div className="mb-1 text-xs text-slate-500">
                    {p.label ? `Sheet ${p.label}` : `Page ${p.page_number}`} · {p.method}
                    {p.ocr_confidence != null && ` · OCR confidence ${p.ocr_confidence}%`}
                  </div>
                  <pre className="whitespace-pre-wrap font-mono text-xs">{p.text || "(no text)"}</pre>
                </div>
              ))}
            {tab === "history" && (
              <ol className="space-y-1 p-3 text-sm">
                {doc.events.map((e, i) => (
                  <li key={i} className="flex gap-3">
                    <span className="w-40 shrink-0 text-xs text-slate-500">{new Date(e.created_at).toLocaleString()}</span>
                    <span className="w-20 shrink-0 font-medium">{e.stage}</span>
                    <span className={e.status === "error" ? "text-red-700" : e.status === "warning" ? "text-amber-700" : ""}>
                      {e.status}
                      {e.duration_ms != null && ` (${e.duration_ms} ms)`}
                      {e.message && <span className="text-slate-500"> — {e.message}</span>}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </section>

        <section className="space-y-4">
          {doc.invoices.length === 0 && !active && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-slate-500">
              No invoices were extracted from this document.
            </div>
          )}
          {doc.invoices.map((inv) => (
            <InvoiceEditor key={`${inv.id}-${inv.version}`} invoice={inv} onSaved={load} />
          ))}
        </section>
      </div>
    </div>
  );
}

function Preview({ doc }: { doc: DocumentDetail }) {
  const url = api.fileUrl(doc.id);
  if (doc.file_type === "pdf") return <iframe src={url} className="h-full w-full" title={doc.filename} />;
  if (doc.file_type === "image")
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt={doc.filename} className="mx-auto max-w-full" />;
  return (
    <div className="p-3 text-sm text-slate-500">
      Spreadsheets have no visual preview; see the “Extracted text” tab for each sheet.{" "}
      <a href={url} className="text-blue-700 underline">
        Download original
      </a>
    </div>
  );
}
