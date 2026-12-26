"use client";

import { type InlineSpan, parseSafeMarkdown } from "@/lib/safeMarkdown";

interface SafeMessageTextProps {
  content: string;
}

function renderSpans(spans: InlineSpan[]) {
  return spans.map((span, idx) => {
    if (span.type === "bold") {
      return (
        <strong key={idx} className="font-bold text-[#2B2321]">
          {span.text}
        </strong>
      );
    }
    if (span.type === "code") {
      return (
        <code
          key={idx}
          className="rounded-md bg-[#FAF6EE] px-1.5 py-0.5 font-mono text-[12px] text-[#2B2321] ring-1 ring-[#E6DDD0]"
        >
          {span.text}
        </code>
      );
    }
    return <span key={idx}>{span.text}</span>;
  });
}

export function SafeMessageText({ content }: SafeMessageTextProps) {
  const blocks = parseSafeMarkdown(content);
  if (blocks.length === 0) return null;

  return (
    <div className="space-y-2">
      {blocks.map((block, idx) => {
        if (block.type === "ordered_list") {
          return (
            <ol key={idx} className="space-y-1.5 pl-0">
              {block.items.map((item, itemIdx) => (
                <li
                  key={itemIdx}
                  className="flex items-start gap-2 rounded-2xl bg-[#FAF6EE] px-3 py-2 ring-1 ring-[#E6DDD0]"
                >
                  <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#F4DC6B] text-[11px] font-extrabold text-[#2B2321]">
                    {item.number}
                  </span>
                  <span className="min-w-0 flex-1 leading-snug">
                    {renderSpans(item.spans)}
                  </span>
                </li>
              ))}
            </ol>
          );
        }

        if (block.type === "unordered_list") {
          return (
            <ul key={idx} className="space-y-1.5 pl-0">
              {block.items.map((spans, itemIdx) => (
                <li
                  key={itemIdx}
                  className="flex items-start gap-2 leading-snug"
                >
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#2B2321]" />
                  <span className="min-w-0 flex-1">{renderSpans(spans)}</span>
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={idx} className="leading-relaxed">
            {renderSpans(block.spans)}
          </p>
        );
      })}
    </div>
  );
}
