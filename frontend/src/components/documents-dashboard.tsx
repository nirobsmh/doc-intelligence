"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type DocStatus, type DocumentSummary } from "@/lib/api";
import { ProgressBar, StatusBadge, formatBytes } from "@/components/ui";

const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";
const ACTIVE: DocStatus[] = ["queued", "processing"];

export function DocumentsDashboard() {
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [filters, setFilters] = useState({ q: "", status: "", needs_review: "" });
  const inputRef = useRef<HTMLInputElement>(null);

  const fetchDocs = useCallback(() => {
    const params: Record<string, string> = {};
    Object.entries(filters).forEach(([k, v]) => v && (params[k] = v));
    return api.listDocuments(params);
  }, [filters]);

  const load = useCallback(async () => {
    try {
      setDocs(await fetchDocs());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [fetchDocs]);

  // Reload when the filters change. The flag drops a stale response if the user
  // keeps typing before an earlier search returns.
  useEffect(() => {
    let cancelled = false;
    fetchDocs().then(
      (d) => {
        if (cancelled) return;
        setDocs(d);
        setError(null);
      },
      (e: Error) => !cancelled && setError(e.message),
    );
    return () => {
      cancelled = true;
    };
  }, [fetchDocs]);

  // Poll while anything is still queued or processing.
  const active = docs.some((d) => ACTIVE.includes(d.status));
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [active, load]);

  async function upload(files: File[]) {
    if (!files.length) return;
    setUploading(true);
    try {
      await api.upload(files);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  const failedCount = docs.filter((d) => d.status === "failed").length;

  return (
    <div className="space-y-6">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          upload(Array.from(e.dataTransfer.files));
        }}
        onClick={() => inputRef.current?.click()}
        className={`cursor-pointer rounded-xl border-2 border-dashed p-8 text-center transition ${
          dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white hover:border-slate-400"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => {
            upload(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        <p className="font-medium">{uploading ? "Uploading…" : "Drop files here or click to upload"}</p>
        <p className="mt-1 text-sm text-slate-500">PDF, JPG, PNG, TIFF, XLSX, XLS, CSV — multiple files at once</p>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      <div className="flex flex-wrap items-center gap-3">
        <input
          placeholder="Filter by filename, supplier, invoice #"
          value={filters.q}
          onChange={(e) => setFilters({ ...filters, q: e.target.value })}
          className="w-72 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
        />
        <select
          value={filters.status}
          onChange={(e) => setFilters({ ...filters, status: e.target.value })}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
        >
          <option value="">All statuses</option>
          {["queued", "processing", "completed", "needs_review", "failed"].map((s) => (
            <option key={s} value={s}>
              {s.replace("_", " ")}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={filters.needs_review === "true"}
            onChange={(e) => setFilters({ ...filters, needs_review: e.target.checked ? "true" : "" })}
          />
          Needs review only
        </label>
        {failedCount > 0 && (
          <button
            onClick={async () => {
              await api.reprocessFailed();
              load();
            }}
            className="ml-auto rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-700"
          >
            Reprocess {failedCount} failed
          </button>
        )}
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-2">File</th>
              <th className="px-4 py-2">Type</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2">Pages</th>
              <th className="px-4 py-2">Invoices</th>
              <th className="px-4 py-2">Issues</th>
              <th className="px-4 py-2">Uploaded</th>
            </tr>
          </thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id} className="border-t border-slate-100 hover:bg-slate-50">
                <td className="px-4 py-2">
                  <Link href={`/documents/${d.id}`} className="font-medium text-blue-700 hover:underline">
                    {d.filename}
                  </Link>
                  <div className="text-xs text-slate-500">{formatBytes(d.size_bytes)}</div>
                  {d.error && <div className="mt-1 text-xs text-red-700">{d.error}</div>}
                </td>
                <td className="px-4 py-2 uppercase text-slate-600">{d.file_type}</td>
                <td className="w-44 px-4 py-2">
                  <StatusBadge status={d.status} />
                  {ACTIVE.includes(d.status) && (
                    <div className="mt-1.5">
                      <ProgressBar value={d.progress} />
                    </div>
                  )}
                </td>
                <td className="px-4 py-2">{d.page_count ?? "—"}</td>
                <td className="px-4 py-2">{d.invoice_count}</td>
                <td className="px-4 py-2">{d.issue_count || "—"}</td>
                <td className="px-4 py-2 text-slate-500">{new Date(d.created_at).toLocaleString()}</td>
              </tr>
            ))}
            {!docs.length && (
              <tr>
                <td colSpan={7} className="px-4 py-10 text-center text-slate-500">
                  No documents yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
