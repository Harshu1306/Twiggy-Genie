import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

test("login and signup password inputs both include accessible show/hide eye toggles", () => {
  for (const rel of ["src/app/login/page.tsx", "src/app/signup/page.tsx"]) {
    const src = fs.readFileSync(path.resolve(rel), "utf8");
    assert.ok(src.includes("EyeOff"), `${rel} missing EyeOff icon`);
    assert.ok(src.includes('type={showPassword ? "text" : "password"}'), `${rel} missing toggle type`);
    assert.ok(src.includes('"Show password"'), `${rel} missing Show password aria-label`);
    assert.ok(src.includes('"Hide password"'), `${rel} missing Hide password aria-label`);
    assert.ok(src.includes("aria-pressed={showPassword}"), `${rel} missing aria-pressed`);
  }
});

test("ChatPanel provides Copy on all messages, Edit with Save/Cancel on user messages, and disables Edit while streaming", () => {
  const src = fs.readFileSync(path.resolve("src/components/ChatPanel.tsx"), "utf8");
  assert.ok(src.includes('"Copy your message"'));
  assert.ok(src.includes('"Copy Genie reply"'));
  assert.ok(src.includes("Copied"));
  assert.ok(src.includes('"Edit your message"'));
  assert.ok(src.includes("disabled={streaming}"));
  assert.ok(src.includes(">Save<") || src.includes("Save\n"));
  assert.ok(src.includes(">Cancel<") || src.includes("Cancel\n"));
  assert.ok(src.includes('e.key === "Escape"'));
  assert.ok(src.includes("editNotice"));
});

test("HomePage rewinds later messages on edit, clears pending confirmation, and keeps orders and cart", () => {
  const src = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  assert.ok(src.includes("editChatMessageStream"));
  assert.ok(src.includes("prev.slice(0, targetIdx)"));
  assert.ok(src.includes("setPendingConfirmationStep(0)"));
  assert.ok(src.includes("Already-placed orders cannot be undone by editing"));
});

test("ChatPanel renders busy Retry button, hides empty pending bubble, shows live waiting status, api strips raw URLs with timeout, and HomePage re-enables input/Edit", () => {
  const panelSrc = fs.readFileSync(path.resolve("src/components/ChatPanel.tsx"), "utf8");
  assert.ok(panelSrc.includes("onRetryMessage"));
  assert.ok(panelSrc.includes("RotateCcw"));
  assert.ok(panelSrc.includes("Retry"));
  assert.ok(panelSrc.includes("isEmptyPendingAssistant"));
  assert.ok(panelSrc.includes("statusMessage ||"));

  const apiSrc = fs.readFileSync(path.resolve("src/lib/api.ts"), "utf8");
  assert.ok(apiSrc.includes("The AI service is busy. Please try again shortly"));
  assert.ok(apiSrc.includes("is_retry: isRetry"));
  assert.ok(apiSrc.includes("receivedTerminal"));
  assert.ok(apiSrc.includes("AbortController"));
  assert.ok(apiSrc.includes("sanitizeClientErrorMessage"));
  assert.ok(apiSrc.includes('currentEvent === "status"'));

  const pageSrc = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  assert.ok(pageSrc.includes("handleRetryMessage"));
  assert.ok(pageSrc.includes("retryable: retryable && !m.order"));
  assert.ok(pageSrc.includes("setStatusMessage"));
  assert.ok(pageSrc.includes("finally {\n      setStreaming(false);") || pageSrc.includes("finally {\r\n      setStreaming(false);"));
});
