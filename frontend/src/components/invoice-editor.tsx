"use client";

import { useState } from "react";
import { api, type Invoice, type LineItem } from "@/lib/api";
import { ConfidenceDot } from "@/components/ui";

const FIELDS: { key: keyof Invoice; label: string; type?: string }[] = [
  { key: "invoice_number", label: "Invoice #" },
  { key: "invoice_date", label: "Date", type: "date" },
  { key: "supplier_name", label: "Supplier" },
  { key: "customer_name", label: "Customer" },
  { key: "currency", label: "Currency" },
  { key: "subtotal", label: "Subtotal" },
  { key: "tax", label: "Tax" },
  { key: "total", label: "Total" },
];

export function InvoiceEditor({ invoice, onSaved }: { invoice: Invoice; onSaved: () => void }) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(FIELDS.map((f) => [f.key, (invoice[f.key] as string | null) ?? ""])),
  );
  const [lines, setLines] = useState<LineItem[]>(invoice.line_items);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const issueFields = new Set(invoice.issues.map((i) => i.field));
  const changed =
    FIELDS.some((f) => (values[f.key] || null) !== ((invoice[f.key] as string | null) ?? null)) ||
    JSON.stringify(lines) !== JSON.stringify(invoice.line_items);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const patch: Record<string, unknown> = {};
      for (const f of FIELDS) {
        const v = values[f.key] || null;
        if (v !== ((invoice[f.key] as string | null) ?? null)) patch[f.key] = v;
      }
      if (JSON.stringify(lines) !== JSON.stringify(invoice.line_items)) {
        patch.line_items = lines.map((l) => ({
          description: l.description || null,
          quantity: l.quantity || null,
          unit_price: l.unit_price || null,
          amount: l.amount || null,
        }));
      }
      await api.correctInvoice(invoice.id, patch);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={`rounded-xl border bg-white ${invoice.needs_review ? "border-amber-300" : "border-slate-200"}`}>
      <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-2 text-sm">
        <span className="font-medium">{invoice.invoice_number ?? "Invoice"}</span>
        <span className="text-slate-500">{invoice.source_ref}</span>
        {invoice.needs_review ? (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">needs review</span>
        ) : (
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs text-emerald-800">ok</span>
        )}
        <span className="ml-auto text-xs text-slate-400">
          {invoice.extractor} · v{invoice.version}
        </span>
      </div>

      {invoice.issues.length > 0 && (
        <ul className="space-y-1 border-b border-slate-100 px-4 py-2 text-sm">
          {invoice.issues.map((i) => (
            <li key={i.id} className={i.severity === "error" ? "text-red-700" : "text-amber-700"}>
              <span className="font-mono text-xs uppercase">{i.code}</span> — {i.message}
            </li>
          ))}
        </ul>
      )}

      <div className="grid grid-cols-2 gap-3 p-4">
        {FIELDS.map((f) => (
          <label key={f.key} className="text-xs text-slate-500">
            <span className="flex items-center gap-1.5">
              <ConfidenceDot level={invoice.field_confidence[f.key]} />
              {f.label}
            </span>
            <input
              type={f.type ?? "text"}
              value={values[f.key]}
              onChange={(e) => setValues({ ...values, [f.key]: e.target.value })}
              className={`mt-1 w-full rounded-md border px-2 py-1 text-sm text-slate-900 ${
                issueFields.has(f.key) ? "border-amber-400 bg-amber-50" : "border-slate-300"
              }`}
            />
          </label>
        ))}
      </div>

      <div className="px-4 pb-4">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr>
              <th className="py-1">Description</th>
              <th className="w-16 py-1">Qty</th>
              <th className="w-24 py-1">Unit price</th>
              <th className="w-24 py-1">Amount</th>
              <th className="w-6" />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                {(["description", "quantity", "unit_price", "amount"] as const).map((k) => (
                  <td key={k} className="py-0.5 pr-1">
                    <input
                      value={l[k] ?? ""}
                      onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))}
                      className="w-full rounded border border-slate-200 px-1.5 py-0.5"
                    />
                  </td>
                ))}
                <td>
                  <button onClick={() => setLines(lines.filter((_, j) => j !== i))} className="text-slate-400 hover:text-red-600">
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          onClick={() => setLines([...lines, { description: "", quantity: "", unit_price: "", amount: "" }])}
          className="mt-1 text-xs text-blue-700 hover:underline"
        >
          + Add line
        </button>
      </div>

      <div className="flex items-center gap-3 border-t border-slate-100 px-4 py-2">
        {error && <span className="text-sm text-red-700">{error}</span>}
        {invoice.corrections.length > 0 && (
          <details className="text-xs text-slate-500">
            <summary className="cursor-pointer">{invoice.corrections.length} correction(s)</summary>
            <ul className="mt-1 space-y-0.5">
              {invoice.corrections.map((c, i) => (
                <li key={i}>
                  {c.field}: {c.old_value ?? "∅"} → {c.new_value ?? "∅"} ({c.corrected_by})
                </li>
              ))}
            </ul>
          </details>
        )}
        <button
          disabled={!changed || saving}
          onClick={save}
          className="ml-auto rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-40"
        >
          {saving ? "Saving…" : "Save corrections"}
        </button>
      </div>
    </div>
  );
}
