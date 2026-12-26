"use client";

import { useEffect, useRef, useState } from "react";
import {
  Check,
  Clock,
  Copy,
  GripVertical,
  Info,
  Loader2,
  Mic,
  MicOff,
  Pencil,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import {
  extractSuggestedDishes,
  looksLikeModelDishList,
  splitSuggestionMessageLayout,
  type SuggestedDishCard,
} from "@/lib/dishIllustration";
import {
  type DraggedDishPayload,
  serializeDraggedDish,
  TWIGGY_DISH_MIME,
} from "@/lib/dragCart";
import {
  type BrowserSpeechRecognition,
  formatSpokenReplyText,
  getSpeechRecognitionCtor,
  getTimeBasedSuggestion,
  HINGLISH_EXAMPLE_CHIP,
  isSpeechSynthesisSupported,
  mergeTranscriptIntoInput,
  type TimeBasedSuggestion,
} from "@/lib/voiceAndTime";
import type { ChatMessage, OrderSummary } from "@/lib/types";
import { DishIllustration } from "./DishIllustration";
import { OrderTracker } from "./OrderTracker";
import { SafeMessageText } from "./SafeMessageText";
import { ToolTrace } from "./ToolTrace";

interface ChatPanelProps {
  messages: ChatMessage[];
  streaming: boolean;
  cartBusy?: boolean;
  statusMessage?: string | null;
  pendingConfirmationStep: number;
  pendingBudgetOverride: boolean;
  editNotice?: string | null;
  onDismissEditNotice?: () => void;
  onSend: (text: string) => void;
  onEditMessage: (messageId: string, newText: string) => void;
  onRetryMessage?: (failedAssistantId: string, promptText: string) => void;
  onOrderChanged: (order: OrderSummary) => void;
  onAddDish?: (dish: DraggedDishPayload) => void;
  onDishDragStart?: (dish: DraggedDishPayload) => void;
  onDishDragEnd?: () => void;
}

const SUGGESTIONS = [
  HINGLISH_EXAMPLE_CHIP,
  "Order something spicy under ₹300 that arrives in 30 minutes",
  "Get me a light Jain lunch",
  "Order my usual",
];

function toDraggedPayload(dish: SuggestedDishCard): DraggedDishPayload {
  return {
    dishId: dish.dishId,
    dishName: dish.dishName,
    price: dish.price,
    restaurantId: dish.restaurantId,
    restaurantName: dish.restaurantName,
    cuisine: dish.cuisine,
  };
}

export function ChatPanel({
  messages,
  streaming,
  cartBusy = false,
  statusMessage,
  pendingConfirmationStep,
  pendingBudgetOverride,
  editNotice,
  onDismissEditNotice,
  onSend,
  onEditMessage,
  onRetryMessage,
  onOrderChanged,
  onAddDish,
  onDishDragStart,
  onDishDragEnd,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const [draggingKey, setDraggingKey] = useState<string | null>(null);
  const [timeSuggestion, setTimeSuggestion] =
    useState<TimeBasedSuggestion | null>(null);
  const [listening, setListening] = useState(false);
  const [heardText, setHeardText] = useState<string | null>(null);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [speakReplies, setSpeakReplies] = useState(false);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const lastSpokenIdRef = useRef<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const refreshTimeChip = () => setTimeSuggestion(getTimeBasedSuggestion());
    refreshTimeChip();
    const timer = window.setInterval(refreshTimeChip, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore cleanup errors
      }
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  useEffect(() => {
    if (!speakReplies || streaming) return;
    if (!isSpeechSynthesisSupported()) return;
    const lastAssistant = [...messages]
      .reverse()
      .find((m) => m.role === "assistant" && m.content.trim().length > 0);
    if (!lastAssistant || lastAssistant.id === lastSpokenIdRef.current) return;
    lastSpokenIdRef.current = lastAssistant.id;
    const spoken = formatSpokenReplyText(lastAssistant.content);
    if (!spoken) return;
    window.speechSynthesis.cancel();
    const utterance = new window.SpeechSynthesisUtterance(spoken);
    utterance.lang = "en-IN";
    window.speechSynthesis.speak(utterance);
  }, [messages, streaming, speakReplies]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  // Cancel any open edit box if Genie starts replying.
  useEffect(() => {
    if (streaming && editingId) {
      setEditingId(null);
      setEditDraft("");
    }
  }, [streaming, editingId]);

  function toggleVoiceInput() {
    if (streaming) return;
    setVoiceNotice(null);

    if (listening) {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setListening(false);
      return;
    }

    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      setVoiceNotice(
        "Voice input is not supported in this browser. Try Chrome or Edge."
      );
      return;
    }

    const recognition = new Ctor();
    recognition.lang = "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;

    recognition.onresult = (event) => {
      const parts: string[] = [];
      for (let i = 0; i < event.results.length; i++) {
        const chunk = event.results[i]?.[0]?.transcript;
        if (chunk) parts.push(chunk);
      }
      const heard = mergeTranscriptIntoInput("", parts.join(" "));
      if (heard) {
        // Show heard text in the input box so the user checks it before sending (never auto-send).
        setInput(heard);
        setHeardText(heard);
      }
    };

    recognition.onerror = (event) => {
      setListening(false);
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        setVoiceNotice("Microphone permission was denied.");
      } else if (event.error === "no-speech") {
        setVoiceNotice("No speech heard. Tap the mic to try again.");
      } else {
        setVoiceNotice("Voice input stopped. Please try again or type instead.");
      }
    };

    recognition.onend = () => {
      setListening(false);
    };

    recognitionRef.current = recognition;
    setHeardText(null);
    setListening(true);
    try {
      recognition.start();
    } catch {
      setListening(false);
      setVoiceNotice("Could not start voice input. Please try again.");
    }
  }

  function toggleSpeakReplies() {
    setVoiceNotice(null);
    if (!speakReplies && !isSpeechSynthesisSupported()) {
      setVoiceNotice("Spoken replies are not supported in this browser.");
      return;
    }
    const next = !speakReplies;
    setSpeakReplies(next);
    if (!next && typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    } else if (next) {
      const latest = [...messages]
        .reverse()
        .find((m) => m.role === "assistant" && m.content.trim().length > 0);
      lastSpokenIdRef.current = latest?.id ?? null;
    }
  }

  function submit(text: string) {
    const trimmed = text.trim();
    if (!trimmed || streaming) return;
    if (listening) {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setListening(false);
    }
    setInput("");
    setHeardText(null);
    setVoiceNotice(null);
    onSend(trimmed);
  }

  async function handleCopy(msg: ChatMessage) {
    try {
      await navigator.clipboard.writeText(msg.content);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = msg.content;
      ta.setAttribute("readonly", "");
      ta.style.position = "absolute";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    setCopiedId(msg.id);
    window.setTimeout(() => {
      setCopiedId((cur) => (cur === msg.id ? null : cur));
    }, 1500);
  }

  function startEdit(msg: ChatMessage) {
    if (streaming) return;
    setEditingId(msg.id);
    setEditDraft(msg.content);
  }

  function cancelEdit() {
    setEditingId(null);
    setEditDraft("");
  }

  function saveEdit(messageId: string) {
    const trimmed = editDraft.trim();
    if (!trimmed || streaming) return;
    setEditingId(null);
    setEditDraft("");
    onEditMessage(messageId, trimmed);
  }

  return (
    <div className="flex min-h-[65vh] flex-col rounded-3xl border border-[#E6DDD0] bg-white shadow-xs lg:h-[calc(100vh-8.5rem)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E6DDD0] px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#F4DC6B] text-[#2B2321]">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-display text-sm font-extrabold text-[#2B2321]">
                Twiggy Genie
              </h1>
              <span className="rounded-full border border-[#E6DDD0] bg-[#FAF6EE] px-2 py-0.5 text-[10px] font-semibold text-[#6C5F5A]">
                Hinglish supported
              </span>
            </div>
            <p className="text-[11px] text-[#6C5F5A]">
              Live MCP client · Guardrails enforced in code
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          {timeSuggestion && (
            <button
              type="button"
              disabled={streaming}
              onClick={() => submit(timeSuggestion.prompt)}
              title={`Local time suggestion: ${timeSuggestion.prompt}`}
              className="btn-lift inline-flex items-center gap-1 rounded-full border border-[#E6C84F] bg-[#FBF2C4] px-2.5 py-1 text-[11px] font-bold text-[#2B2321] hover:bg-[#F4DC6B] disabled:opacity-45"
            >
              <Clock className="h-3 w-3" />
              <span>{timeSuggestion.label}</span>
            </button>
          )}
          <button
            type="button"
            onClick={toggleSpeakReplies}
            aria-pressed={speakReplies}
            aria-label={
              speakReplies ? "Mute spoken replies" : "Read replies aloud"
            }
            title={
              speakReplies ? "Mute spoken replies" : "Read replies aloud"
            }
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition focus:outline-none focus:ring-2 focus:ring-[#2B2321] ${
              speakReplies
                ? "border-[#2B2321] bg-[#2B2321] text-[#FAF6EE]"
                : "border-[#E6DDD0] bg-[#FAF6EE] text-[#6C5F5A] hover:text-[#2B2321]"
            }`}
          >
            {speakReplies ? (
              <Volume2 className="h-3.5 w-3.5 text-[#F4DC6B]" />
            ) : (
              <VolumeX className="h-3.5 w-3.5" />
            )}
            <span className="hidden sm:inline">
              {speakReplies ? "Voice on" : "Read aloud"}
            </span>
          </button>
        </div>
      </div>

      {editNotice && (
        <div
          role="status"
          className="flex items-start justify-between gap-2 border-b border-[#E6C84F] bg-[#FBF2C4] px-4 py-2.5 text-xs text-[#2B2321]"
        >
          <div className="flex items-start gap-1.5">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A5A00]" />
            <span>{editNotice}</span>
          </div>
          {onDismissEditNotice && (
            <button
              type="button"
              onClick={onDismissEditNotice}
              aria-label="Dismiss notice"
              className="rounded-lg p-0.5 text-[#2B2321] hover:bg-[#F4DC6B] focus:outline-none focus:ring-2 focus:ring-[#2B2321]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Message list */}
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-5">
        {messages.length === 0 && (
          <div className="mx-auto max-w-lg py-10 text-center">
            <div className="mx-auto mb-3 inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-[#F4DC6B] text-[#2B2321]">
              <Sparkles className="h-5 w-5" />
            </div>
            <h2 className="font-display text-xl font-extrabold text-[#2B2321]">
              Food ordering, just ask
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-[#6C5F5A]">
              Genie respects your diet, allergens, and budget automatically, and
              always shows a preview before ordering. Drag any suggested dish
              into Live Cart or tap Add.
            </p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              {timeSuggestion && (
                <button
                  type="button"
                  onClick={() => submit(timeSuggestion.prompt)}
                  className="btn-lift inline-flex items-center gap-1.5 rounded-full border border-[#E6C84F] bg-[#FBF2C4] px-3.5 py-2 text-xs font-bold text-[#2B2321] hover:border-[#2B2321] hover:bg-[#F4DC6B]"
                >
                  <Clock className="h-3.5 w-3.5" />
                  {timeSuggestion.label}
                </button>
              )}
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => submit(s)}
                  className="btn-lift rounded-full border border-[#E6DDD0] bg-[#FAF6EE] px-3.5 py-2 text-xs font-semibold text-[#2B2321] hover:border-[#2B2321] hover:bg-[#F4DC6B]"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg, msgIdx) => {
          const isUser = msg.role === "user";
          const isEditing = isUser && editingId === msg.id;
          const isCopied = copiedId === msg.id;
          const isEmptyPendingAssistant =
            !isUser &&
            !msg.content.trim() &&
            (!msg.tool_calls || msg.tool_calls.length === 0) &&
            !msg.order &&
            !msg.error;
          if (isEmptyPendingAssistant) {
            return null;
          }
          const prevUserPrompt =
            !isUser && msgIdx > 0 && messages[msgIdx - 1]?.role === "user"
              ? messages[msgIdx - 1].content
              : undefined;
          const isCartPreviewTurn =
            !isUser &&
            !!msg.tool_calls?.some(
              (tc) =>
                tc.ok !== false &&
                (tc.name === "preview_order" || tc.name === "add_to_cart")
            );
          const suggestedDishes =
            !isUser && !msg.order
              ? extractSuggestedDishes(
                  msg.tool_calls,
                  msg.content,
                  prevUserPrompt,
                  msg.suggested_dishes
                )
              : [];
          const suggestionLayout = !isUser
            ? splitSuggestionMessageLayout(
                msg.content,
                suggestedDishes,
                isCartPreviewTurn
              )
            : { hideBodyText: false, heading: null, followUp: null };
          const suppressUngroundedDishText =
            !isUser &&
            !isCartPreviewTurn &&
            !msg.order &&
            !msg.error &&
            suggestedDishes.length === 0 &&
            looksLikeModelDishList(msg.content);

          return (
            <div
              key={msg.id}
              className={`flex flex-col ${
                isUser ? "items-end" : "items-start"
              }`}
            >
              {isEditing ? (
                <div className="w-full max-w-[92%] rounded-3xl border border-[#2B2321] bg-[#FAF6EE] p-3.5 sm:max-w-[85%]">
                  <label
                    htmlFor={`edit-msg-${msg.id}`}
                    className="mb-1.5 block text-[11px] font-bold text-[#2B2321]"
                  >
                    Edit your message
                  </label>
                  <textarea
                    id={`edit-msg-${msg.id}`}
                    rows={2}
                    value={editDraft}
                    onChange={(e) => setEditDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        e.preventDefault();
                        cancelEdit();
                      } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                        e.preventDefault();
                        saveEdit(msg.id);
                      }
                    }}
                    className="w-full rounded-2xl border border-[#E6DDD0] bg-white px-3 py-2 text-sm text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
                    autoFocus
                  />
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[10px] text-[#6C5F5A]">
                      Saving removes later chat messages and requires a fresh
                      confirmation.
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={cancelEdit}
                        className="rounded-full border border-[#E6DDD0] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#2B2321] hover:bg-[#FAF6EE] focus:outline-none focus:ring-2 focus:ring-[#2B2321]"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={streaming || !editDraft.trim()}
                        onClick={() => saveEdit(msg.id)}
                        className="btn-lift rounded-full bg-[#2B2321] px-3.5 py-1.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] focus:outline-none focus:ring-2 focus:ring-[#F4DC6B] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        Save
                      </button>
                    </div>
                  </div>
                </div>
              ) : (
                <>
                  <div
                    className={`max-w-[94%] rounded-3xl px-4 py-3 text-sm leading-relaxed sm:max-w-[86%] ${
                      isUser
                        ? "bg-[#2B2321] text-[#FAF6EE]"
                        : msg.error
                        ? "border border-[#E6C84F] bg-[#FBF2C4]/75 text-[#2B2321] shadow-xs"
                        : "border border-[#E6DDD0] bg-[#FFFDF8] text-[#2B2321] shadow-xs"
                    }`}
                  >
                    {!isUser && msg.tool_calls && (
                      <ToolTrace items={msg.tool_calls} />
                    )}

                    {isUser ? (
                      <div className="whitespace-pre-wrap">{msg.content}</div>
                    ) : suppressUngroundedDishText ? (
                      <p className="text-sm text-[#2B2321]">
                        I couldn&apos;t verify matching dishes from menu tools.
                        Please try rephrasing or adjusting your filters.
                      </p>
                    ) : suggestionLayout.hideBodyText ? (
                      suggestionLayout.heading && (
                        <p className="font-display text-sm font-bold text-[#2B2321]">
                          {suggestionLayout.heading}
                        </p>
                      )
                    ) : (
                      <SafeMessageText content={msg.content} />
                    )}

                    {!isUser &&
                      msg.error &&
                      msg.retryable &&
                      msg.retryPrompt &&
                      onRetryMessage && (
                        <div className="mt-2.5 flex items-center gap-2">
                          <button
                            type="button"
                            disabled={streaming}
                            onClick={() =>
                              onRetryMessage(msg.id, msg.retryPrompt!)
                            }
                            className="btn-lift inline-flex items-center gap-1.5 rounded-full bg-[#2B2321] px-3.5 py-1.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] focus:outline-none focus:ring-2 focus:ring-[#F4DC6B] disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            Retry
                          </button>
                        </div>
                      )}

                    {suggestedDishes.length > 0 && (
                      <div className="mt-2.5 space-y-2">
                        {suggestedDishes.every((d) => d.isAlternative) &&
                          (!suggestionLayout.heading ||
                            !/alternatives?/i.test(
                              suggestionLayout.heading
                            )) && (
                            <div className="text-[11px] font-bold uppercase tracking-wide text-[#6C5F5A]">
                              Alternatives
                            </div>
                          )}
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {suggestedDishes.map((dish, dishIdx) => {
                            const cardKey = `${msg.id}-${dish.dishId}-${dish.dishName}`;
                            const payload = toDraggedPayload(dish);
                            const isCardDragging = draggingKey === cardKey;
                            const canInteract = !streaming && !cartBusy;

                            return (
                              <div
                                key={cardKey}
                                draggable={canInteract}
                                onDragStart={(e) => {
                                  if (!canInteract) {
                                    e.preventDefault();
                                    return;
                                  }
                                  const encoded = serializeDraggedDish(payload);
                                  e.dataTransfer.setData(
                                    TWIGGY_DISH_MIME,
                                    encoded
                                  );
                                  e.dataTransfer.setData("text/plain", encoded);
                                  e.dataTransfer.effectAllowed = "copy";
                                  setDraggingKey(cardKey);
                                  onDishDragStart?.(payload);
                                }}
                                onDragEnd={() => {
                                  setDraggingKey(null);
                                  onDishDragEnd?.();
                                }}
                                className={`group flex items-center gap-2.5 rounded-2xl border p-2.5 transition ${
                                  isCardDragging
                                    ? "scale-[0.98] border-[#2B2321] bg-[#FBF2C4]/70 opacity-75"
                                    : "border-[#E6DDD0] bg-[#FAF6EE] hover:border-[#2B2321]/45 hover:bg-white"
                                } ${
                                  canInteract
                                    ? "cursor-grab active:cursor-grabbing"
                                    : ""
                                }`}
                              >
                                <div className="flex shrink-0 flex-col items-center gap-1">
                                  {!isCartPreviewTurn && (
                                    <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-[#F4DC6B] text-[10px] font-extrabold text-[#2B2321]">
                                      {dishIdx + 1}
                                    </span>
                                  )}
                                  <span
                                    aria-hidden="true"
                                    title="Drag into Live Cart"
                                    className="hidden text-[#8A7B74] group-hover:text-[#2B2321] sm:inline-flex"
                                  >
                                    <GripVertical className="h-3.5 w-3.5" />
                                  </span>
                                </div>
                                <DishIllustration
                                  dishName={dish.dishName}
                                  cuisine={dish.cuisine}
                                  size="md"
                                />
                                <div className="min-w-0 flex-1">
                                  <div className="truncate text-xs font-bold text-[#2B2321]">
                                    {dish.quantity ? `${dish.quantity}x ` : ""}
                                    {dish.dishName}
                                  </div>
                                  {dish.restaurantName && (
                                    <div className="truncate text-[11px] text-[#6C5F5A]">
                                      {dish.restaurantName}
                                    </div>
                                  )}
                                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-[#6C5F5A]">
                                    <span className="font-bold text-[#2B2321]">
                                      ₹{dish.price}
                                    </span>
                                    {typeof dish.etaMinutes === "number" && (
                                      <span className="text-[10px] font-medium text-[#6C5F5A]">
                                        ~{dish.etaMinutes} min
                                      </span>
                                    )}
                                    {typeof dish.spiceLevel === "number" && (
                                      <span className="text-[10px] text-[#6C5F5A]">
                                        spice {dish.spiceLevel}/5
                                      </span>
                                    )}
                                  </div>
                                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5">
                                    <div className="flex flex-wrap items-center gap-1">
                                      {dish.jainFriendly ? (
                                        <span className="rounded-full bg-[#EAF6EE] px-2 py-0.5 text-[10px] font-bold text-[#246A47]">
                                          Jain
                                        </span>
                                      ) : (
                                        dish.vegType && (
                                          <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold capitalize text-[#2B2321] ring-1 ring-[#E6DDD0]">
                                            {dish.vegType}
                                          </span>
                                        )
                                      )}
                                      {dish.jainFriendly && dish.vegType && (
                                        <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold capitalize text-[#2B2321] ring-1 ring-[#E6DDD0]">
                                          {dish.vegType}
                                        </span>
                                      )}
                                    </div>
                                    {onAddDish && (
                                      <button
                                        type="button"
                                        disabled={!canInteract}
                                        onClick={() => onAddDish(payload)}
                                        aria-label={`Add ${dish.dishName} to cart`}
                                        className="btn-lift inline-flex shrink-0 items-center gap-1 rounded-full bg-[#F4DC6B] px-2.5 py-1 text-[11px] font-bold text-[#2B2321] hover:bg-[#EBD052] focus:outline-none focus:ring-2 focus:ring-[#2B2321] disabled:cursor-not-allowed disabled:opacity-45"
                                      >
                                        <Plus className="h-3 w-3" />
                                        Add
                                      </button>
                                    )}
                                  </div>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-[#8A7B74]">
                          <span>Illustrative image</span>
                          {onAddDish && (
                            <span>
                              Drag a card into Live Cart or click Add
                            </span>
                          )}
                        </div>
                        {suggestionLayout.hideBodyText &&
                          suggestionLayout.followUp && (
                            <p className="pt-1 text-sm font-medium text-[#2B2321]">
                              {suggestionLayout.followUp}
                            </p>
                          )}
                      </div>
                    )}

                    {!isUser && msg.order && (
                      <OrderTracker
                        initialOrder={msg.order}
                        onOrderChanged={onOrderChanged}
                      />
                    )}

                    {!isUser && msg.metrics && (
                      <div className="mt-2 flex flex-wrap gap-2 border-t border-[#E6DDD0] pt-1.5 text-[10px] text-[#8A7B74]">
                        <span>{msg.metrics.tool_call_count} tool calls</span>
                        <span>·</span>
                        <span>{Math.round(msg.metrics.latency_ms)} ms</span>
                      </div>
                    )}
                  </div>

                  {/* Keyboard & mobile-accessible action bar under each message */}
                  {(isUser || msg.content.trim().length > 0) && (
                    <div
                      className={`mt-1 flex items-center gap-1 text-[11px] text-[#6C5F5A] ${
                        isUser ? "justify-end pr-1" : "justify-start pl-1"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => handleCopy(msg)}
                        aria-label={
                          isUser ? "Copy your message" : "Copy Genie reply"
                        }
                        className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[#6C5F5A] transition hover:bg-[#FAF6EE] hover:text-[#2B2321] focus:outline-none focus:ring-2 focus:ring-[#2B2321]"
                      >
                        {isCopied ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-[#246A47]" />
                            <span className="font-semibold text-[#246A47]">
                              Copied
                            </span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            <span>Copy</span>
                          </>
                        )}
                      </button>

                      {isUser && (
                        <button
                          type="button"
                          disabled={streaming}
                          onClick={() => startEdit(msg)}
                          aria-label="Edit your message"
                          className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[#6C5F5A] transition hover:bg-[#FAF6EE] hover:text-[#2B2321] focus:outline-none focus:ring-2 focus:ring-[#2B2321] disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                          <span>Edit</span>
                        </button>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          );
        })}

        {streaming && (
          <div className="flex items-center gap-2 text-xs font-medium text-[#6C5F5A]">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[#2B2321]" />
            <span>{statusMessage || "Genie is working via MCP tools..."}</span>
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Explicit Confirmation / Budget Override Quick Bar */}
      {!streaming &&
        (pendingConfirmationStep > 0 || pendingBudgetOverride) && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E6C84F] bg-[#FBF2C4] px-4 py-2.5 text-xs">
            <span className="font-semibold text-[#2B2321]">
              {pendingBudgetOverride
                ? "Total exceeds your profile default budget. Allow override?"
                : pendingConfirmationStep === 2
                ? "High-value order (> ₹2,000): second explicit confirmation required."
                : "Cart preview ready. Confirm to place your order?"}
            </span>
            <button
              type="button"
              onClick={() =>
                submit(
                  pendingBudgetOverride ? "Yes, override my budget" : "Yes"
                )
              }
              className="btn-lift flex items-center gap-1 rounded-full bg-[#2B2321] px-3.5 py-1.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431]"
            >
              <Check className="h-3.5 w-3.5 text-[#F4DC6B]" />
              {pendingBudgetOverride
                ? "Yes, override budget"
                : pendingConfirmationStep === 2
                ? "Yes, confirm high-value order"
                : "Yes, place order"}
            </button>
          </div>
        )}

      {/* Voice status / heard transcript / browser support notice */}
      {(listening || heardText || voiceNotice) && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 border-t border-[#E6DDD0] bg-[#FAF6EE] px-4 py-1.5 text-[11px] text-[#2B2321]"
        >
          <span>
            {voiceNotice ? (
              voiceNotice
            ) : listening ? (
              "Listening… speak now. Your words will appear in the box before sending."
            ) : (
              <>
                Heard: <strong>&ldquo;{heardText}&rdquo;</strong> — check the
                box and press Send.
              </>
            )}
          </span>
          <button
            type="button"
            onClick={() => {
              setHeardText(null);
              setVoiceNotice(null);
            }}
            aria-label="Dismiss voice notice"
            className="rounded p-0.5 text-[#6C5F5A] hover:text-[#2B2321]"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(input);
        }}
        className="flex items-center gap-2 border-t border-[#E6DDD0] p-3.5"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            if (heardText) setHeardText(null);
          }}
          disabled={streaming}
          placeholder="Ask Genie in English or Hinglish (e.g. 'kuch teekha 300 ke andar', 'yes', 'haan')..."
          className="flex-1 rounded-full border border-[#E6DDD0] bg-[#FAF6EE] px-4 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:bg-white focus:ring-2 focus:ring-[#F4DC6B] disabled:opacity-60"
        />
        <button
          type="button"
          disabled={streaming}
          onClick={toggleVoiceInput}
          aria-pressed={listening}
          aria-label={listening ? "Stop voice input" : "Start voice input"}
          title={listening ? "Stop listening" : "Speak your request"}
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full border transition focus:outline-none focus:ring-2 focus:ring-[#2B2321] disabled:opacity-40 ${
            listening
              ? "border-[#B43B2E] bg-[#FCECE9] text-[#B43B2E]"
              : "border-[#E6DDD0] bg-[#FAF6EE] text-[#2B2321] hover:border-[#2B2321] hover:bg-[#F4DC6B]"
          }`}
        >
          {listening ? (
            <MicOff className="h-4 w-4" />
          ) : (
            <Mic className="h-4 w-4" />
          )}
        </button>
        <button
          type="submit"
          disabled={streaming || !input.trim()}
          className="btn-lift flex items-center gap-1.5 rounded-full bg-[#2B2321] px-5 py-2.5 text-sm font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:opacity-40"
        >
          <Send className="h-4 w-4 text-[#F4DC6B]" />
          Send
        </button>
      </form>
    </div>
  );
}
