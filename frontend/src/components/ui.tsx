import type { DocStatus } from "@/lib/api";

const STATUS_STYLE: Record<DocStatus, string> = {
  queued: "bg-slate-100 text-slate-700",
  processing: "bg-blue-100 text-blue-800",
  completed: "bg-emerald-100 text-emerald-800",
  needs_review: "bg-amber-100 text-amber-800",
  failed: "bg-red-100 text-red-800",
};

export function StatusBadge({ status }: { status: DocStatus }) {
  return (
    <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[status]}`}>
      {status.replace("_", " ")}
    </span>
  );
}

export function ProgressBar({ value }: { value: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
      <div className="h-full bg-blue-600 transition-all" style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  );
}

const CONF_STYLE: Record<string, string> = {
  high: "bg-emerald-500",
  medium: "bg-amber-400",
  low: "bg-red-500",
  verified: "bg-blue-600",
};

export function ConfidenceDot({ level }: { level?: string }) {
  if (!level) return <span className="inline-block h-2 w-2 rounded-full bg-slate-300" title="not extracted" />;
  return <span className={`inline-block h-2 w-2 rounded-full ${CONF_STYLE[level] ?? "bg-slate-300"}`} title={`confidence: ${level}`} />;
}

export function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Render ts_headline output safely: only <mark> tags are honoured, everything else is text. */
export function Highlighted({ text }: { text: string }) {
  const parts = text.split(/<mark>(.*?)<\/mark>/g);
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? (
          <mark key={i} className="rounded bg-yellow-200 px-0.5">
            {p}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  );
}
