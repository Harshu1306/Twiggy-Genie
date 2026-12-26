"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Loader2, Send, Sparkles } from "lucide-react";
import { extractSuggestedDishes } from "@/lib/dishIllustration";
import type { ChatMessage, OrderSummary } from "@/lib/types";
import { DishIllustration } from "./DishIllustration";
import { OrderTracker } from "./OrderTracker";
import { ToolTrace } from "./ToolTrace";

interface ChatPanelProps {
  messages: ChatMessage[];
  streaming: boolean;
  pendingConfirmationStep: number;
  pendingBudgetOverride: boolean;
  onSend: (text: string) => void;
  onOrderChanged: (order: OrderSummary) => void;
}

const SUGGESTIONS = [
  "Order something spicy under ₹300 that arrives in 30 minutes",
  "Get me a light Jain lunch",
  "Order my usual",
  "Something nice",
];

export function ChatPanel({
  messages,
  streaming,
  pendingConfirmationStep,
  pendingBudgetOverride,
  onSend,
  onOrderChanged,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  function submit(text: string) {
    const trimmed = text.trim();
    if (!trimmed || streaming) return;
    setInput("");
    onSend(trimmed);
  }

  return (
    <div className="flex min-h-[65vh] flex-col rounded-2xl border border-slate-200 bg-white shadow-sm lg:h-[calc(100vh-8.5rem)]">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-orange-600 text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-sm font-semibold text-slate-900">
              Twiggy Genie
            </h1>
            <p className="text-[11px] text-slate-500">
              Live MCP client · Guardrails enforced in code
            </p>
          </div>
        </div>
      </div>

      {/* Message list */}
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {messages.length === 0 && (
          <div className="mx-auto max-w-lg py-10 text-center">
            <h2 className="text-base font-semibold text-slate-900">
              What are you craving today?
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Genie respects your diet, allergens, and budget automatically, and
              always shows a preview before ordering.
            </p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => submit(s)}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 hover:border-orange-300 hover:bg-orange-50 hover:text-orange-800"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg) => {
          const suggestedDishes =
            msg.role === "assistant" && !msg.order
              ? extractSuggestedDishes(msg.tool_calls, msg.content)
              : [];

          return (
            <div
              key={msg.id}
              className={`flex ${
                msg.role === "user" ? "justify-end" : "justify-start"
              }`}
            >
              <div
                className={`max-w-[92%] rounded-2xl px-4 py-3 text-sm leading-relaxed sm:max-w-[85%] ${
                  msg.role === "user"
                    ? "bg-slate-900 text-white"
                    : "border border-slate-200 bg-white text-slate-800 shadow-xs"
                }`}
              >
                {msg.role === "assistant" && msg.tool_calls && (
                  <ToolTrace items={msg.tool_calls} />
                )}

                <div className="whitespace-pre-wrap">{msg.content}</div>

                {suggestedDishes.length > 0 && (
                  <div className="mt-3 space-y-1.5">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {suggestedDishes.map((dish) => (
                        <div
                          key={`${dish.dishId}-${dish.dishName}`}
                          className="flex items-center gap-2.5 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2"
                        >
                          <DishIllustration
                            dishName={dish.dishName}
                            cuisine={dish.cuisine}
                            size="md"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-xs font-semibold text-slate-900">
                              {dish.quantity ? `${dish.quantity}x ` : ""}
                              {dish.dishName}
                            </div>
                            {dish.restaurantName && (
                              <div className="truncate text-[11px] text-slate-500">
                                {dish.restaurantName}
                              </div>
                            )}
                            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
                              <span className="font-semibold text-slate-900">
                                ₹{dish.price}
                              </span>
                              {dish.vegType && (
                                <span className="rounded bg-white px-1.5 py-0.5 text-[10px] capitalize text-slate-600 ring-1 ring-slate-200">
                                  {dish.vegType}
                                </span>
                              )}
                              {typeof dish.spiceLevel === "number" && (
                                <span className="text-[10px] text-slate-500">
                                  spice {dish.spiceLevel}/5
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                    <p className="text-[10px] text-slate-400">
                      Illustrative image
                    </p>
                  </div>
                )}

                {msg.role === "assistant" && msg.order && (
                  <OrderTracker
                    initialOrder={msg.order}
                    onOrderChanged={onOrderChanged}
                  />
                )}

                {msg.role === "assistant" && msg.metrics && (
                  <div className="mt-2 flex flex-wrap gap-2 border-t border-slate-100 pt-1.5 text-[10px] text-slate-400">
                    <span>{msg.metrics.tool_call_count} tool calls</span>
                    <span>·</span>
                    <span>{Math.round(msg.metrics.latency_ms)} ms</span>
                  </div>
                )}
              </div>
            </div>
          );
        })}

        {streaming && (
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-orange-600" />
            <span>Genie is working via MCP tools...</span>
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Explicit Confirmation / Budget Override Quick Bar */}
      {!streaming &&
        (pendingConfirmationStep > 0 || pendingBudgetOverride) && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-amber-200 bg-amber-50 px-4 py-2 text-xs">
            <span className="font-medium text-amber-900">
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
              className="flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <Check className="h-3.5 w-3.5" />
              {pendingBudgetOverride
                ? "Yes, override budget"
                : pendingConfirmationStep === 2
                ? "Yes, confirm high-value order"
                : "Yes, place order"}
            </button>
          </div>
        )}

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(input);
        }}
        className="flex items-center gap-2 border-t border-slate-100 p-3"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={streaming}
          placeholder="Ask Genie (e.g. 'spicy veg under 300, no peanuts', 'make it two', 'yes')..."
          className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-orange-500 focus:bg-white disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={streaming || !input.trim()}
          className="flex items-center gap-1.5 rounded-xl bg-orange-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 disabled:opacity-40"
        >
          <Send className="h-4 w-4" />
          Send
        </button>
      </form>
    </div>
  );
}
