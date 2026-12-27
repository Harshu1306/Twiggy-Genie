export type TimeMealSlot = "breakfast" | "lunch" | "snacks" | "dinner";

export interface TimeBasedSuggestion {
  slot: TimeMealSlot;
  label: string;
  prompt: string;
}

export const HINGLISH_EXAMPLE_CHIP =
  "Kuch teekha mangwao 300 ke andar, peanut nahi";

export function getTimeBasedSuggestion(date: Date = new Date()): TimeBasedSuggestion {
  const hour = date.getHours();
  if (hour >= 5 && hour < 11) {
    return {
      slot: "breakfast",
      label: "Breakfast ideas",
      prompt: "Suggest a quick safe breakfast",
    };
  }
  if (hour >= 11 && hour < 16) {
    return {
      slot: "lunch",
      label: "Lunch ideas",
      prompt: "Suggest a filling safe lunch",
    };
  }
  if (hour >= 16 && hour < 19) {
    return {
      slot: "snacks",
      label: "Evening snacks",
      prompt: "Suggest some safe evening snacks",
    };
  }
  return {
    slot: "dinner",
    label: "Dinner ideas",
    prompt: "Suggest a good safe dinner",
  };
}

export interface BrowserSpeechRecognitionEvent {
  results: ArrayLike<{
    isFinal?: boolean;
    0?: { transcript?: string; confidence?: number };
  }>;
}

export interface BrowserSpeechRecognitionErrorEvent {
  error?: string;
}

export interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives?: number;
  onresult: ((event: BrowserSpeechRecognitionEvent) => void) | null;
  onerror: ((event: BrowserSpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort?: () => void;
}

export type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;

export function getSpeechRecognitionCtor(
  win: unknown = typeof window !== "undefined" ? window : undefined
): SpeechRecognitionCtor | null {
  if (!win || typeof win !== "object") return null;
  const obj = win as Record<string, unknown>;
  const ctor = obj.SpeechRecognition ?? obj.webkitSpeechRecognition;
  return typeof ctor === "function" ? (ctor as SpeechRecognitionCtor) : null;
}

export function isSpeechRecognitionSupported(
  win: unknown = typeof window !== "undefined" ? window : undefined
): boolean {
  return getSpeechRecognitionCtor(win) !== null;
}

export function isLowConfidenceVoiceResult(
  transcript: string,
  confidence?: number
): boolean {
  const cleaned = (transcript || "").trim();
  if (!cleaned || !/[a-z0-9\u0900-\u097F]/i.test(cleaned)) {
    return true;
  }
  if (typeof confidence === "number" && confidence > 0 && confidence < 0.45) {
    return true;
  }
  return false;
}

export function formatVoiceRecognitionError(errorCode?: string): string {
  switch (errorCode) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission was denied. Allow mic access in your browser settings to use voice ordering.";
    case "audio-capture":
      return "No microphone was detected. Check your microphone connection or type your message.";
    case "no-speech":
      return "No speech heard. Tap the mic and speak clearly when ready.";
    case "network":
      return "Voice recognition hit a network issue. Please try again or type your message.";
    case "aborted":
      return "";
    default:
      return "Voice input stopped. Please try again or type instead.";
  }
}

export function mergeTranscriptIntoInput(
  _existingInput: string,
  transcript: string
): string {
  return (transcript || "").replace(/\s+/g, " ").trim();
}
