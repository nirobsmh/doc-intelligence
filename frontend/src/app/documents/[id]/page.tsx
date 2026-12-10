import { Suspense } from "react";
import { DocumentView } from "@/components/document-view";

export default function DocumentPage({ params }: PageProps<"/documents/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading document…</p>}>
      <DocumentView params={params} />
    </Suspense>
  );
}
