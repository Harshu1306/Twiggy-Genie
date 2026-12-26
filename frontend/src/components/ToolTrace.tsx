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
import {
  formatToolDuration,
  formatToolStatus,
  formatToolTraceSummary,
} from "@/lib/toolTraceSummary";
import type { ToolTraceItem } from "@/lib/types";

export function ToolTrace({ items }: { items: ToolTraceItem[] }) {
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});

  if (!items || items.length === 0) return null;

  return (
    <div className="mb-2.5 space-y-1.5">
      <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#8A7B74]">
        <Wrench className="h-3 w-3" />
        <span>Steps ({items.length})</span>
      </div>
      {items.map((item, idx) => {
        const isOpen = !!expanded[idx];
        const isBlocked = item.ok === false;
        const summary = formatToolTraceSummary(item);
        const status = formatToolStatus(item);
        const durationLabel = formatToolDuration(item.duration_ms);

        return (
          <div
            key={`${item.name}-${idx}`}
            className={`rounded-2xl border text-xs transition-colors ${
              item.pending
                ? "border-[#E6C84F] bg-[#FBF2C4]/70"
                : isBlocked
                ? "border-[#B43B2E]/30 bg-[#FCECE9]"
                : "border-[#E6DDD0] bg-[#FAF6EE]"
            }`}
          >
            <div className="flex items-center justify-between gap-2 px-3 py-2">
              <div className="flex min-w-0 items-center gap-2">
                {item.pending ? (
                  <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#8A5A00]" />
                ) : isBlocked ? (
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-[#B43B2E]" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#246A47]" />
                )}
                <span
                  className={`truncate font-semibold ${
                    isBlocked ? "text-[#B43B2E]" : "text-[#2B2321]"
                  }`}
                >
                  {summary}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    status.tone === "pending"
                      ? "bg-[#F4DC6B] text-[#2B2321]"
                      : status.tone === "blocked"
                      ? "bg-white text-[#B43B2E] ring-1 ring-[#B43B2E]/25"
                      : "bg-[#EAF6EE] text-[#246A47]"
                  }`}
                >
                  {status.label}
                </span>
                {durationLabel && (
                  <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-medium text-[#6C5F5A] ring-1 ring-[#E6DDD0]">
                    {durationLabel}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() =>
                    setExpanded((prev) => ({ ...prev, [idx]: !prev[idx] }))
                  }
                  aria-expanded={isOpen}
                  className="flex shrink-0 items-center gap-0.5 text-[11px] font-semibold text-[#6C5F5A] hover:text-[#2B2321]"
                >
                  <span>{isOpen ? "Hide details" : "View details"}</span>
                  {isOpen ? (
                    <ChevronDown className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5" />
                  )}
                </button>
              </div>
            </div>

            {isOpen && (
              <div className="space-y-2 border-t border-[#E6DDD0] px-3 py-2.5 font-mono text-[11px]">
                <div className="flex flex-wrap items-center gap-2 text-[10px] text-[#6C5F5A]">
                  <span>
                    Tool:{" "}
                    <code className="font-bold text-[#2B2321]">{item.name}</code>
                  </span>
                  <span>·</span>
                  <span>Status: {status.label}</span>
                  {durationLabel && (
                    <>
                      <span>·</span>
                      <span>Duration: {durationLabel}</span>
                    </>
                  )}
                  {item.error_code && (
                    <span className="rounded-full bg-[#FCECE9] px-2 py-0.5 font-semibold text-[#B43B2E]">
                      {item.error_code}
                    </span>
                  )}
                </div>
                <div>
                  <div className="mb-0.5 text-[10px] font-semibold uppercase text-[#8A7B74]">
                    Arguments
                  </div>
                  <pre className="max-h-36 overflow-auto rounded-xl border border-[#E6DDD0] bg-white p-2 text-[#2B2321]">
                    {JSON.stringify(item.arguments, null, 2)}
                  </pre>
                </div>
                {item.result && (
                  <div>
                    <div className="mb-0.5 text-[10px] font-semibold uppercase text-[#8A7B74]">
                      MCP Result
                    </div>
                    <pre className="max-h-52 overflow-auto rounded-xl border border-[#E6DDD0] bg-white p-2 text-[#2B2321]">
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
