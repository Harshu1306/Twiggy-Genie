import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  formatVoiceRecognitionError,
  getTimeBasedSuggestion,
  HINGLISH_EXAMPLE_CHIP,
  isLowConfidenceVoiceResult,
  isSpeechRecognitionSupported,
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

test("speech-to-text browser support and transcript helpers behave safely", () => {
  assert.equal(isSpeechRecognitionSupported({}), false);
  assert.equal(
    isSpeechRecognitionSupported({ webkitSpeechRecognition: function () {} }),
    true
  );
  assert.equal(
    isSpeechRecognitionSupported({ SpeechRecognition: function () {} }),
    true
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

test("ChatPanel keeps Web Speech API speech-to-text and completely removes TTS playback", () => {
  const src = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  const apiSrc = fs.readFileSync(path.resolve("src/lib/api.ts"), "utf8");

  // 1. All TTS (ElevenLabs and browser speechSynthesis) and speaker UI controls removed
  assert.ok(!src.includes("speechSynthesis"));
  assert.ok(!src.includes("SpeechSynthesisUtterance"));
  assert.ok(!src.includes("fetchTtsAudioStream"));
  assert.ok(!src.includes("getTtsStatus"));
  assert.ok(!src.includes("playStreamedMpeg"));
  assert.ok(!src.includes("MediaSource"));
  assert.ok(!src.includes("Volume2"));
  assert.ok(!src.includes("VolumeX"));
  assert.ok(!src.includes("Read replies aloud"));
  assert.ok(!src.includes("Mute spoken replies"));
  assert.ok(!src.includes("Replay Genie reply aloud"));
  assert.ok(!src.includes("AI-generated voice"));
  assert.ok(!src.includes("ELEVENLABS"));
  assert.ok(!apiSrc.includes("/api/tts"));
  assert.ok(!apiSrc.includes("fetchTtsAudioStream"));
  assert.ok(!apiSrc.includes("getTtsStatus"));

  // 2. Speech-to-Text microphone button & review-before-send preserved
  assert.ok(src.includes("Start voice input"));
  assert.ok(src.includes("Stop voice input"));
  assert.ok(src.includes("Voice input is not supported in this browser"));
  assert.ok(src.includes("setInput(heard)"));

  // Ensure onresult never auto-sends voice input before user reviews/edits it
  const onResultStart = src.indexOf("recognition.onresult");
  const onErrorStart = src.indexOf("recognition.onerror");
  assert.ok(onResultStart > 0 && onErrorStart > onResultStart);
  const onResultBody = src.slice(onResultStart, onErrorStart);
  assert.ok(!onResultBody.includes("submit("));
  assert.ok(!onResultBody.includes("onSend("));

  // 3. Hinglish label + example chip + time-based chip preserved
  assert.ok(src.includes("Hinglish supported"));
  assert.ok(src.includes("HINGLISH_EXAMPLE_CHIP"));
  assert.ok(src.includes("getTimeBasedSuggestion"));
  assert.ok(src.includes("timeSuggestion.label"));
  assert.ok(src.includes("submit(timeSuggestion.prompt)"));

  // 4. STT status indicators preserved
  assert.ok(src.includes("Listening"));
  assert.ok(src.includes("Processing"));
});

test("voice recognition confidence and error helpers handle browser error codes", () => {
  assert.equal(isLowConfidenceVoiceResult("   "), true);
  assert.equal(isLowConfidenceVoiceResult("yes", 0.3), true);
  assert.equal(isLowConfidenceVoiceResult("order masala dosa", 0.92), false);
  assert.ok(
    formatVoiceRecognitionError("not-allowed")
      .toLowerCase()
      .includes("microphone permission")
  );
  assert.ok(
    formatVoiceRecognitionError("audio-capture")
      .toLowerCase()
      .includes("no microphone")
  );
  assert.equal(formatVoiceRecognitionError("aborted"), "");
});
