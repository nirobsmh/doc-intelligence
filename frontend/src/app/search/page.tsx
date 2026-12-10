"use client";

import Link from "next/link";
import { useState } from "react";
import { api, type SearchHit } from "@/lib/api";
import { Highlighted } from "@/components/ui";

const MODES = [
  { id: "hybrid", label: "Hybrid" },
  { id: "keyword", label: "Keyword" },
  { id: "semantic", label: "Semantic" },
];

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function run(e?: React.FormEvent) {
    e?.preventDefault();
    if (q.trim().length < 2) return;
    setLoading(true);
    try {
      setHits(await api.search(q, mode));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <form onSubmit={run} className="flex flex-wrap gap-2">
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder='e.g. "office chairs from Acme" or INV-2024-001'
          className="min-w-72 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2"
        />
        <div className="flex rounded-lg border border-slate-300 bg-white p-0.5">
          {MODES.map((m) => (
            <button
              type="button"
              key={m.id}
              onClick={() => setMode(m.id)}
              className={`rounded-md px-3 py-1.5 text-sm ${mode === m.id ? "bg-slate-900 text-white" : ""}`}
            >
              {m.label}
            </button>
          ))}
        </div>
        <button className="rounded-lg bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700">
          {loading ? "Searching…" : "Search"}
        </button>
      </form>
      {error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</div>}
      {hits && (
        <ul className="space-y-2">
          {hits.length === 0 && <li className="text-slate-500">No results.</li>}
          {hits.map((h) => (
            <li key={h.document_id} className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-baseline gap-2">
                <Link href={`/documents/${h.document_id}`} className="font-medium text-blue-700 hover:underline">
                  {h.filename}
                </Link>
                {h.page_number != null && <span className="text-xs text-slate-500">page {h.page_number}</span>}
                <span className="ml-auto font-mono text-xs text-slate-400">score {h.score}</span>
              </div>
              <p className="mt-1 text-sm text-slate-700">
                <Highlighted text={h.snippet} />
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
