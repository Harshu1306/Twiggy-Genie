import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  formatSpokenReplyText,
  getTimeBasedSuggestion,
  HINGLISH_EXAMPLE_CHIP,
  isSpeechRecognitionSupported,
  isSpeechSynthesisSupported,
  mergeTranscriptIntoInput,
} from "./voiceAndTime.ts";

test("getTimeBasedSuggestion maps local hours to breakfast, lunch, snacks, and dinner", () => {
  const b = getTimeBasedSuggestion(new Date(2026, 0, 1, 8, 30));
  assert.equal(b.slot, "breakfast");
  assert.ok(b.prompt.toLowerCase().includes("breakfast"));

  const l = getTimeBasedSuggestion(new Date(2026, 0, 1, 13, 0));
  assert.equal(l.slot, "lunch");
  assert.ok(l.prompt.toLowerCase().includes("lunch"));

  const s = getTimeBasedSuggestion(new Date(2026, 0, 1, 17, 15));
  assert.equal(s.slot, "snacks");
  assert.ok(s.prompt.toLowerCase().includes("snacks"));

  const d1 = getTimeBasedSuggestion(new Date(2026, 0, 1, 21, 0));
  assert.equal(d1.slot, "dinner");
  assert.ok(d1.prompt.toLowerCase().includes("dinner"));

  const d2 = getTimeBasedSuggestion(new Date(2026, 0, 1, 1, 0));
  assert.equal(d2.slot, "dinner");
});

test("voice support detection and transcript/speech helpers behave safely", () => {
  assert.equal(isSpeechRecognitionSupported({}), false);
  assert.equal(
    isSpeechRecognitionSupported({ webkitSpeechRecognition: function () {} }),
    true
  );
  assert.equal(
    isSpeechRecognitionSupported({ SpeechRecognition: function () {} }),
    true
  );

  assert.equal(isSpeechSynthesisSupported({}), false);
  assert.equal(
    isSpeechSynthesisSupported({
      speechSynthesis: {},
      SpeechSynthesisUtterance: function () {},
    }),
    true
  );

  assert.equal(
    formatSpokenReplyText("**Millet Khichdi** — `₹190`\nWhich one would you like?"),
    "Millet Khichdi — ₹190 Which one would you like?"
  );
  assert.equal(
    mergeTranscriptIntoInput("", "  kuch   teekha  300 ke andar "),
    "kuch teekha 300 ke andar"
  );
  assert.equal(
    HINGLISH_EXAMPLE_CHIP,
    "Kuch teekha mangwao 300 ke andar, peanut nahi"
  );
});

test("ChatPanel exposes mic beside Send, speaker toggle, Hinglish chip/label, and local-time chip without auto-sending voice", () => {
  const src = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  // 1. Voice input & spoken replies
  assert.ok(src.includes("Start voice input"));
  assert.ok(src.includes("Stop voice input"));
  assert.ok(src.includes("Voice input is not supported in this browser"));
  assert.ok(src.includes("Spoken replies are not supported in this browser"));
  assert.ok(src.includes("Read replies aloud"));
  assert.ok(src.includes("Mute spoken replies"));
  assert.ok(src.includes("setInput(heard)"));
  // Ensure onresult never auto-sends voice input before user inspects it
  const onResultStart = src.indexOf("recognition.onresult");
  const onErrorStart = src.indexOf("recognition.onerror");
  assert.ok(onResultStart > 0 && onErrorStart > onResultStart);
  const onResultBody = src.slice(onResultStart, onErrorStart);
  assert.ok(!onResultBody.includes("submit("));
  assert.ok(!onResultBody.includes("onSend("));

  // 2. Hinglish label + example chip
  assert.ok(src.includes("Hinglish supported"));
  assert.ok(src.includes("HINGLISH_EXAMPLE_CHIP"));

  // 3. Time-based suggestion chip
  assert.ok(src.includes("getTimeBasedSuggestion"));
  assert.ok(src.includes("timeSuggestion.label"));
  assert.ok(src.includes("submit(timeSuggestion.prompt)"));

  // 4. Confirm no group orders or weather added
  assert.ok(!src.toLowerCase().includes("open-meteo"));
  assert.ok(!src.toLowerCase().includes("group order"));
});
