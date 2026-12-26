import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { parseInlineMarkdown, parseSafeMarkdown } from "./safeMarkdown.ts";

test("parseInlineMarkdown renders bold cleanly and strips stray ** markers", () => {
  const spans = parseInlineMarkdown("**Kadai Paneer** — ₹272 with stray ** text");
  assert.deepEqual(spans, [
    { type: "bold", text: "Kadai Paneer" },
    { type: "text", text: " — ₹272 with stray  text" },
  ]);
  assert.ok(!spans.some((s) => s.text.includes("**")));
});

test("parseSafeMarkdown converts Markdown tables into clean list items without |---|", () => {
  const raw = [
    "Here are your lunch options:",
    "| Dish | Restaurant | Price | ETA | Spice |",
    "|---|---|---|---|---|",
    "| **Kadai Paneer** | Dosa Co 25 | ₹272 | 26 | 3/5 |",
    "| **Mysore Masala Dosa** | Chaat Hub 1 | ₹286 | 22 min | 4/5 |",
    "",
    "Which one would you like?",
  ].join("\n");

  const blocks = parseSafeMarkdown(raw);
  assert.equal(blocks.length, 3);
  assert.equal(blocks[0].type, "paragraph");
  assert.equal(blocks[1].type, "unordered_list");
  assert.equal(blocks[2].type, "paragraph");

  if (blocks[1].type === "unordered_list") {
    assert.equal(blocks[1].items.length, 2);
    const allText = blocks[1].items
      .flat()
      .map((s) => s.text)
      .join(" ");
    assert.ok(allText.includes("Kadai Paneer"));
    assert.ok(allText.includes("Mysore Masala Dosa"));
    assert.ok(!allText.includes("|---|"));
    assert.ok(!allText.includes("|"));
    assert.ok(!allText.includes("**"));
  }
});

test("parseSafeMarkdown parses numbered suggestions and preserves raw HTML as inert plain text", () => {
  const raw = [
    "1. **Paneer Biryani** — Royal Corner, ₹286, ~25 min ETA, spice 3/5",
    "2. **Idli Sambar** — Chaat Hub 1, ₹286, ~22 min ETA, spice 2/5",
    "Note: <script>alert(1)</script>",
  ].join("\n");

  const blocks = parseSafeMarkdown(raw);
  assert.equal(blocks[0].type, "ordered_list");
  if (blocks[0].type === "ordered_list") {
    assert.equal(blocks[0].items.length, 2);
    assert.equal(blocks[0].items[0].number, 1);
    assert.equal(blocks[0].items[0].spans[0].type, "bold");
    assert.equal(blocks[0].items[0].spans[0].text, "Paneer Biryani");
  }

  // SafeMessageText must NEVER use dangerouslySetInnerHTML
  const compSrc = fs.readFileSync(
    path.resolve("src/components/SafeMessageText.tsx"),
    "utf8"
  );
  assert.ok(!compSrc.includes("dangerouslySetInnerHTML"));

  const chatSrc = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  assert.ok(chatSrc.includes("SafeMessageText"));

  const pageSrc = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  assert.ok(pageSrc.includes("const cartRes = await getCart();"));
});
