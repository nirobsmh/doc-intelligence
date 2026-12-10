"use client";

import { useEffect, useState } from "react";
import { api, type DocumentSummary, type ReconcileResult } from "@/lib/api";

const STATUS_STYLE = {
  match: "bg-emerald-100 text-emerald-800",
  mismatch: "bg-red-100 text-red-800",
  missing_left: "bg-amber-100 text-amber-800",
  missing_right: "bg-amber-100 text-amber-800",
};

export default function ReconcilePage() {
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [result, setResult] = useState<ReconcileResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listDocuments({ limit: "200" })
      .then((d) => setDocs(d.filter((x) => x.invoice_count > 0)))
      .catch((e) => setError(e.message));
  }, []);

  async function run() {
    try {
      setResult(await api.reconcile(left, right));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const select = (value: string, set: (v: string) => void, label: string) => (
    <label className="flex-1 text-sm">
      <span className="text-slate-500">{label}</span>
      <select value={value} onChange={(e) => set(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2">
        <option value="">Choose a document…</option>
        {docs.map((d) => (
          <option key={d.id} value={d.id}>
            {d.filename} ({d.invoice_count} invoices)
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Match invoices between two documents by invoice number and compare every field — e.g. a scanned PDF batch
        against the Excel ledger, or two PDFs of the same invoices.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        {select(left, setLeft, "Left document")}
        {select(right, setRight, "Right document")}
        <button
          disabled={!left || !right || left === right}
          onClick={run}
          className="rounded-lg bg-blue-600 px-4 py-2 font-medium text-white disabled:opacity-40"
        >
          Cross-verify
        </button>
      </div>
      {error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</div>}
      {result && (
        <>
          <div className="flex gap-4 text-sm">
            <span>✅ {result.matched} match</span>
            <span>❌ {result.mismatched} mismatch</span>
            <span>⚠️ {result.missing_right} only in left</span>
            <span>⚠️ {result.missing_left} only in right</span>
          </div>
          <table className="w-full rounded-xl border border-slate-200 bg-white text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-2">Invoice #</th>
                <th className="px-4 py-2">Result</th>
                <th className="px-4 py-2">Differences (left → right)</th>
              </tr>
            </thead>
            <tbody>
              {result.results.map((r) => (
                <tr key={r.invoice_number} className="border-t border-slate-100 align-top">
                  <td className="px-4 py-2 font-mono">{r.invoice_number}</td>
                  <td className="px-4 py-2">
                    <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS_STYLE[r.status]}`}>{r.status.replace("_", " ")}</span>
                  </td>
                  <td className="px-4 py-2">
                    {r.differences.map((d) => (
                      <div key={d.field}>
                        <span className="font-medium">{d.field}</span>: {d.left ?? "∅"} → {d.right ?? "∅"}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
