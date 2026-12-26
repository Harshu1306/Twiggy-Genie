"use client";

import { useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  ShieldAlert,
  Wrench,
} from "lucide-react";
import { formatToolTraceSummary } from "@/lib/toolTraceSummary";
import type { ToolTraceItem } from "@/lib/types";

export function ToolTrace({ items }: { items: ToolTraceItem[] }) {
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});

  if (!items || items.length === 0) return null;

  return (
    <div className="mb-2.5 space-y-1.5">
      <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
        <Wrench className="h-3 w-3" />
        <span>Steps ({items.length})</span>
      </div>
      {items.map((item, idx) => {
        const isOpen = !!expanded[idx];
        const isBlocked = item.ok === false;
        const summary = formatToolTraceSummary(item);

        return (
          <div
            key={`${item.name}-${idx}`}
            className={`rounded-lg border text-xs transition-colors ${
              item.pending
                ? "border-amber-200 bg-amber-50/70"
                : isBlocked
                ? "border-rose-200 bg-rose-50/80"
                : "border-slate-200 bg-slate-50"
            }`}
          >
            <div className="flex items-center justify-between gap-2 px-2.5 py-1.5">
              <div className="flex min-w-0 items-center gap-2">
                {item.pending ? (
                  <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-amber-600" />
                ) : isBlocked ? (
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-rose-600" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                )}
                <span
                  className={`truncate font-medium ${
                    isBlocked ? "text-rose-800" : "text-slate-800"
                  }`}
                >
                  {summary}
                </span>
              </div>
              <button
                type="button"
                onClick={() =>
                  setExpanded((prev) => ({ ...prev, [idx]: !prev[idx] }))
                }
                aria-expanded={isOpen}
                className="flex shrink-0 items-center gap-0.5 text-[11px] font-medium text-slate-500 hover:text-slate-800"
              >
                <span>{isOpen ? "Hide details" : "View details"}</span>
                {isOpen ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
              </button>
            </div>

            {isOpen && (
              <div className="space-y-2 border-t border-slate-200/70 px-2.5 py-2 font-mono text-[11px]">
                <div className="text-[10px] text-slate-500">
                  Tool: <code className="font-semibold text-slate-700">{item.name}</code>
                  {item.error_code && (
                    <span className="ml-2 rounded bg-rose-100 px-1.5 py-0.5 font-semibold text-rose-700">
                      {item.error_code}
                    </span>
                  )}
                </div>
                <div>
                  <div className="mb-0.5 text-[10px] font-semibold uppercase text-slate-400">
                    Arguments
                  </div>
                  <pre className="max-h-36 overflow-auto rounded bg-white p-2 text-slate-700">
                    {JSON.stringify(item.arguments, null, 2)}
                  </pre>
                </div>
                {item.result && (
                  <div>
                    <div className="mb-0.5 text-[10px] font-semibold uppercase text-slate-400">
                      MCP Result
                    </div>
                    <pre className="max-h-52 overflow-auto rounded bg-white p-2 text-slate-700">
                      {JSON.stringify(item.result, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
