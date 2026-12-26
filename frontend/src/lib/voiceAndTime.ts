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
    0?: { transcript?: string };
  }>;
}

export interface BrowserSpeechRecognitionErrorEvent {
  error?: string;
}

export interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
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

export function isSpeechSynthesisSupported(
  win: unknown = typeof window !== "undefined" ? window : undefined
): boolean {
  if (!win || typeof win !== "object") return false;
  const obj = win as Record<string, unknown>;
  return (
    typeof obj.speechSynthesis === "object" &&
    obj.speechSynthesis !== null &&
    typeof obj.SpeechSynthesisUtterance === "function"
  );
}

export function formatSpokenReplyText(content: string): string {
  return (content || "")
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^\s*#+\s*/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function mergeTranscriptIntoInput(
  _existingInput: string,
  transcript: string
): string {
  return (transcript || "").replace(/\s+/g, " ").trim();
}
