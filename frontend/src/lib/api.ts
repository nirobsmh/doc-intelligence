export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// Demo convenience only: a key in the browser is visible to users. In production put the API
// behind a server-side proxy (Next route handler) that injects the key.
const API_KEY = process.env.NEXT_PUBLIC_API_KEY ?? "";

export type DocStatus = "queued" | "processing" | "completed" | "needs_review" | "failed";

export interface Issue {
  id: number;
  code: string;
  severity: "error" | "warning";
  field: string | null;
  message: string;
}

export interface LineItem {
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
}

export interface Correction {
  field: string;
  old_value: string | null;
  new_value: string | null;
  corrected_by: string;
  created_at: string;
}

export interface Invoice {
  id: string;
  document_id: string;
  source_ref: string | null;
  page_start: number | null;
  page_end: number | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: string | null;
  tax: string | null;
  total: string | null;
  currency: string | null;
  line_items: LineItem[];
  field_confidence: Record<string, string>;
  extractor: string;
  needs_review: boolean;
  version: number;
  issues: Issue[];
  corrections: Correction[];
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type: string;
  size_bytes: number;
  status: DocStatus;
  progress: number;
  page_count: number | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  invoice_count: number;
  issue_count: number;
}

export interface ProcessingEvent {
  stage: string;
  status: string;
  message: string | null;
  duration_ms: number | null;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  invoices: Invoice[];
  events: ProcessingEvent[];
  pages: { page_number: number; label: string | null; method: string; ocr_confidence: number | null; chars?: number; text?: string }[];
}

export interface SearchHit {
  document_id: string;
  filename: string;
  invoice_id: string | null;
  snippet: string;
  score: number;
  page_number: number | null;
}

export interface ReconcileResult {
  matched: number;
  mismatched: number;
  missing_left: number;
  missing_right: number;
  results: {
    invoice_number: string;
    left_invoice_id: string | null;
    right_invoice_id: string | null;
    status: "match" | "mismatch" | "missing_left" | "missing_right";
    differences: { field: string; left: string | null; right: string | null }[];
  }[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (API_KEY) headers.set("X-API-Key", API_KEY);
  if (init?.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {}
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listDocuments: (params: Record<string, string> = {}) =>
    request<DocumentSummary[]>(`/api/documents?${new URLSearchParams(params)}`),
  getDocument: (id: string) => request<DocumentDetail>(`/api/documents/${id}?include_text=true`),
  upload: (files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return request<DocumentSummary[]>("/api/documents", { method: "POST", body: fd });
  },
  reprocess: (id: string) => request<DocumentSummary>(`/api/documents/${id}/reprocess`, { method: "POST" }),
  reprocessFailed: () => request<{ requeued: string[] }>("/api/jobs/reprocess-failed", { method: "POST" }),
  correctInvoice: (id: string, patch: Record<string, unknown>) =>
    request<Invoice>(`/api/invoices/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  search: (q: string, mode: string) =>
    request<SearchHit[]>(`/api/search?${new URLSearchParams({ q, mode })}`),
  reconcile: (left: string, right: string) =>
    request<ReconcileResult>("/api/reconcile", {
      method: "POST",
      body: JSON.stringify({ left_document_id: left, right_document_id: right }),
    }),
  fileUrl: (id: string) => `${API_URL}/api/documents/${id}/file`,
};
