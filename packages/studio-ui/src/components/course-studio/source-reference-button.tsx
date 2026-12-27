import { TextQuote } from "lucide-react";

export function SourceReferenceButton({
  label,
  title,
  onClick,
}: {
  label: string;
  title: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-emerald-200 bg-emerald-50 text-emerald-700 shadow-sm transition hover:border-emerald-300 hover:bg-emerald-100 hover:text-emerald-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300"
      title={title}
      aria-label={label}
      onClick={onClick}
    >
      <TextQuote aria-hidden="true" className="h-4 w-4" />
    </button>
  );
}
