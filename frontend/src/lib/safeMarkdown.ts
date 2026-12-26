export type InlineSpan =
  | { type: "text"; text: string }
  | { type: "bold"; text: string }
  | { type: "code"; text: string };

export type MarkdownBlock =
  | { type: "paragraph"; spans: InlineSpan[] }
  | {
      type: "ordered_list";
      items: { number: number; spans: InlineSpan[] }[];
    }
  | { type: "unordered_list"; items: InlineSpan[][] };

const TABLE_SEPARATOR_RE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/;
const ORDERED_ITEM_RE = /^\s*(\d+)[.)]\s+(.+)$/;
const UNORDERED_ITEM_RE = /^\s*[-*•]\s+(.+)$/;
const HEADING_RE = /^\s*#{1,6}\s+(.+)$/;

function isPipeRow(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = trimmed
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
  return cells.length >= 2 && cells.some((c) => c.length > 0);
}

function splitPipeRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim())
    .filter((c) => c.length > 0);
}

/**
 * Parse inline **bold** and `code` spans safely as plain data (never raw HTML).
 * Strips any stray unmatched ** markers so raw Markdown never leaks into chat.
 */
export function parseInlineMarkdown(input: string): InlineSpan[] {
  const spans: InlineSpan[] = [];
  const tokenRe = /\*\*([^*]+?)\*\*|`([^`]+?)`/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRe.exec(input)) !== null) {
    if (match.index > lastIndex) {
      const plain = input.slice(lastIndex, match.index).replace(/\*\*/g, "");
      if (plain) spans.push({ type: "text", text: plain });
    }
    if (match[1] !== undefined) {
      spans.push({ type: "bold", text: match[1] });
    } else if (match[2] !== undefined) {
      spans.push({ type: "code", text: match[2] });
    }
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < input.length) {
    const rest = input.slice(lastIndex).replace(/\*\*/g, "");
    if (rest) spans.push({ type: "text", text: rest });
  }

  return spans.length > 0 ? spans : [{ type: "text", text: "" }];
}

/**
 * Convert Genie text into safe structured blocks:
 * - Converts any accidental Markdown tables (|---|) into clean list items
 * - Parses ordered (1., 2.) and unordered (-, *) lists
 * - Renders headings and **bold** safely without any HTML parsing
 */
export function parseSafeMarkdown(raw: string): MarkdownBlock[] {
  const lines = (raw || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Skip stray Markdown table separator lines (e.g. |---|---|)
    if (TABLE_SEPARATOR_RE.test(trimmed)) {
      i += 1;
      continue;
    }

    // Convert Markdown tables into clean readable bullet items (never showing raw |---|)
    if (
      isPipeRow(line) &&
      i + 1 < lines.length &&
      TABLE_SEPARATOR_RE.test(lines[i + 1].trim())
    ) {
      const headers = splitPipeRow(line).map((h) => h.replace(/\*\*/g, ""));
      i += 2; // skip header & separator row
      const tableItems: InlineSpan[][] = [];
      while (i < lines.length && isPipeRow(lines[i]) && !TABLE_SEPARATOR_RE.test(lines[i].trim())) {
        const cells = splitPipeRow(lines[i]);
        if (cells.length > 0) {
          const [first, ...rest] = cells;
          const restText = rest
            .map((val, idx) => {
              const cleanVal = val.replace(/\*\*/g, "");
              const hdr = headers[idx + 1];
              if (
                hdr &&
                /spice/i.test(hdr) &&
                !/spice/i.test(cleanVal)
              ) {
                return `spice ${cleanVal}`;
              }
              if (hdr && /eta/i.test(hdr) && !/eta|min/i.test(cleanVal)) {
                return `${cleanVal} min ETA`;
              }
              return cleanVal;
            })
            .filter(Boolean)
            .join(" · ");
          const formatted = restText ? `**${first.replace(/\*\*/g, "")}** — ${restText}` : `**${first.replace(/\*\*/g, "")}**`;
          tableItems.push(parseInlineMarkdown(formatted));
        }
        i += 1;
      }
      if (tableItems.length > 0) {
        blocks.push({ type: "unordered_list", items: tableItems });
      }
      continue;
    }

    // Ordered list (1. ..., 2. ...)
    const ordMatch = ORDERED_ITEM_RE.exec(line);
    if (ordMatch) {
      const items: { number: number; spans: InlineSpan[] }[] = [];
      while (i < lines.length) {
        const m = ORDERED_ITEM_RE.exec(lines[i]);
        if (!m) break;
        items.push({
          number: Number.parseInt(m[1], 10),
          spans: parseInlineMarkdown(m[2].trim()),
        });
        i += 1;
      }
      blocks.push({ type: "ordered_list", items });
      continue;
    }

    // Unordered list (- ..., * ..., • ...)
    const unordMatch = UNORDERED_ITEM_RE.exec(line);
    if (unordMatch) {
      const items: InlineSpan[][] = [];
      while (i < lines.length) {
        const m = UNORDERED_ITEM_RE.exec(lines[i]);
        if (!m) break;
        items.push(parseInlineMarkdown(m[1].trim()));
        i += 1;
      }
      blocks.push({ type: "unordered_list", items });
      continue;
    }

    // Markdown heading (### Heading) -> bold paragraph
    const headMatch = HEADING_RE.exec(line);
    if (headMatch) {
      const cleanHeading = headMatch[1].trim().replace(/\*\*/g, "");
      blocks.push({
        type: "paragraph",
        spans: [{ type: "bold", text: cleanHeading }],
      });
      i += 1;
      continue;
    }

    // Regular paragraph line
    blocks.push({
      type: "paragraph",
      spans: parseInlineMarkdown(trimmed),
    });
    i += 1;
  }

  return blocks;
}
