"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  History,
  LogOut,
  Plus,
  Sparkles,
  User as UserIcon,
} from "lucide-react";
import { CartPanel } from "@/components/CartPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { DishIllustration } from "@/components/DishIllustration";
import { PreferencesPanel } from "@/components/PreferencesPanel";
import {
  clearCart,
  clearStoredToken,
  createChatSession,
  editChatMessageStream,
  getCart,
  getProfile,
  getStoredToken,
  listOrders,
  sendChatMessageStream,
  type StreamCallbacks,
  updateCartItemQty,
} from "@/lib/api";
import type {
  CartSummary,
  ChatMessage,
  OrderSummary,
  ProfileUpdateResponse,
  UserProfile,
} from "@/lib/types";

export default function HomePage() {
  const router = useRouter();
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [cart, setCart] = useState<CartSummary | null>(null);
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [cartBusy, setCartBusy] = useState(false);
  const [pendingConfirmationStep, setPendingConfirmationStep] = useState(0);
  const [pendingBudgetOverride, setPendingBudgetOverride] = useState(false);
  const [editNotice, setEditNotice] = useState<string | null>(null);
  const [cuisineByRestaurantId, setCuisineByRestaurantId] = useState<
    Record<string, string>
  >({});

  const initWorkspace = useCallback(async () => {
    const token = getStoredToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    try {
      const [prof, cartRes, ordList, sess] = await Promise.all([
        getProfile(),
        getCart(),
        listOrders(),
        createChatSession(),
      ]);
      setProfile(prof);
      setCart(cartRes.cart);
      setOrders(ordList);
      setSessionId(sess.id);
    } catch {
      clearStoredToken();
      router.replace("/login");
    }
  }, [router]);

  useEffect(() => {
    initWorkspace();
  }, [initWorkspace]);

  async function startNewChat() {
    if (streaming) return;
    const sess = await createChatSession();
    setSessionId(sess.id);
    setMessages([]);
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
    setEditNotice(null);
  }

  async function handleUpdateQty(dishId: string, qty: number) {
    setCartBusy(true);
    try {
      const res = await updateCartItemQty(dishId, qty);
      setCart(res.cart);
      setPendingConfirmationStep(0);
    } finally {
      setCartBusy(false);
    }
  }

  async function handleClearCart() {
    setCartBusy(true);
    try {
      const res = await clearCart();
      setCart(res.cart);
      setPendingConfirmationStep(0);
      setPendingBudgetOverride(false);
    } finally {
      setCartBusy(false);
    }
  }

  function handleOrderChanged(updated: OrderSummary) {
    setOrders((prev) => {
      const exists = prev.some((o) => o.id === updated.id);
      if (exists) {
        return prev.map((o) => (o.id === updated.id ? updated : o));
      }
      return [updated, ...prev];
    });
  }

  function buildStreamCallbacks(
    tempUserMsgId: string,
    assistantMsgId: string,
    promptText: string
  ): StreamCallbacks {
    return {
      onUserMessage(payload) {
        if (!payload.id) return;
        setMessages((prev) =>
          prev.map((m) =>
            m.id === tempUserMsgId ? { ...m, id: payload.id } : m
          )
        );
      },
      onEditNotice(payload) {
        if (payload.notice) {
          setEditNotice(payload.notice);
        }
      },
      onToolCall(tc) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  tool_calls: [
                    ...(m.tool_calls || []),
                    { name: tc.name, arguments: tc.arguments, pending: true },
                  ],
                }
              : m
          )
        );
      },
      onToolResult(tr) {
        // Capture restaurant_id -> cuisine from existing MCP tool responses for illustration fallback
        if (tr.ok !== false && tr.result) {
          const discovered: Record<string, string> = {};
          if (
            tr.name === "search_restaurants" &&
            Array.isArray(tr.result.restaurants)
          ) {
            for (const r of tr.result.restaurants as Record<string, unknown>[]) {
              if (typeof r.id === "string" && typeof r.cuisine === "string") {
                discovered[r.id] = r.cuisine;
              }
            }
          } else if (tr.name === "get_menu" && tr.result.restaurant) {
            const r = tr.result.restaurant as Record<string, unknown>;
            if (typeof r.id === "string" && typeof r.cuisine === "string") {
              discovered[r.id] = r.cuisine;
            }
          }
          if (Object.keys(discovered).length > 0) {
            setCuisineByRestaurantId((prev) => ({ ...prev, ...discovered }));
          }
        }
        setMessages((prev) =>
          prev.map((m) => {
            if (m.id !== assistantMsgId) return m;
            const list = [...(m.tool_calls || [])];
            const lastPendingIdx = list.findIndex(
              (item) => item.name === tr.name && item.pending
            );
            if (lastPendingIdx >= 0) {
              list[lastPendingIdx] = { ...tr, pending: false };
            } else {
              list.push({ ...tr, pending: false });
            }
            return { ...m, tool_calls: list };
          })
        );
      },
      onCartUpdate(updatedCart) {
        setCart(updatedCart);
      },
      onOrderUpdate(order) {
        handleOrderChanged(order);
        setMessages((prev) =>
          prev.map((m) => (m.id === assistantMsgId ? { ...m, order } : m))
        );
      },
      onToken(chunk) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, content: m.content + chunk } : m
          )
        );
      },
      onDone(payload) {
        setPendingConfirmationStep(payload.pending_confirmation_step || 0);
        setPendingBudgetOverride(!!payload.pending_budget_override_needed);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  id: payload.message_id || m.id,
                  content: payload.content || m.content,
                  tool_calls: payload.tool_calls || m.tool_calls,
                  error: false,
                  retryable: false,
                  retryPrompt: undefined,
                  metrics: payload.metrics,
                }
              : m
          )
        );
        setStreaming(false);
      },
      onError(errMsg, retryable = true) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  content: errMsg,
                  error: true,
                  retryable: retryable && !m.order,
                  retryPrompt: promptText,
                }
              : m
          )
        );
        setStreaming(false);
      },
    };
  }

  async function handleSend(text: string) {
    if (!sessionId || streaming) return;

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: text },
      { id: assistantMsgId, role: "assistant", content: "", tool_calls: [] },
    ]);
    setStreaming(true);

    try {
      await sendChatMessageStream(
        sessionId,
        text,
        buildStreamCallbacks(userMsgId, assistantMsgId, text),
        false
      );
    } finally {
      setStreaming(false);
    }
  }

  async function handleRetryMessage(
    failedAssistantId: string,
    promptText: string
  ) {
    if (!sessionId || streaming) return;

    const freshAssistantId = `a-retry-${Date.now()}`;
    setMessages((prev) =>
      prev.map((m) =>
        m.id === failedAssistantId
          ? {
              id: freshAssistantId,
              role: "assistant",
              content: "",
              tool_calls: [],
              error: false,
              retryable: false,
            }
          : m
      )
    );
    setStreaming(true);

    try {
      await sendChatMessageStream(
        sessionId,
        promptText,
        buildStreamCallbacks("", freshAssistantId, promptText),
        true
      );
    } finally {
      setStreaming(false);
    }
  }

  async function handleEditMessage(messageId: string, newText: string) {
    if (!sessionId || streaming) return;

    const targetIdx = messages.findIndex((m) => m.id === messageId);
    if (targetIdx === -1) return;

    const truncatedSlice = messages.slice(targetIdx);
    const hadPlacedOrders = truncatedSlice.some((m) => !!m.order);
    if (hadPlacedOrders) {
      setEditNotice(
        "Already-placed orders cannot be undone by editing and remain in Recent Orders."
      );
    } else {
      setEditNotice(null);
    }

    const tempUserMsgId = `u-edit-${Date.now()}`;
    const assistantMsgId = `a-edit-${Date.now()}`;

    // Remove the edited message and all later messages from the chat view;
    // keep the Live Cart and Recent Orders intact, and clear pending confirmations.
    setMessages((prev) => [
      ...prev.slice(0, targetIdx),
      { id: tempUserMsgId, role: "user", content: newText },
      { id: assistantMsgId, role: "assistant", content: "", tool_calls: [] },
    ]);
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
    setStreaming(true);

    try {
      await editChatMessageStream(
        sessionId,
        messageId,
        newText,
        buildStreamCallbacks(tempUserMsgId, assistantMsgId, newText)
      );
    } finally {
      setStreaming(false);
    }
  }

  function handlePreferencesSaved(updated: ProfileUpdateResponse) {
    setProfile(updated);
    if (updated.cart) {
      setCart(updated.cart);
    }
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
  }

  function handleLogout() {
    clearStoredToken();
    router.replace("/login");
  }

  if (!profile) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading Twiggy Genie...
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Bar */}
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-600 text-white">
                <Sparkles className="h-4 w-4" />
              </div>
              <span className="text-base font-bold text-slate-900">
                Twiggy Genie
              </span>
            </div>
            <div className="hidden items-center gap-1.5 text-xs md:flex">
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700">
                {profile.city}
              </span>
              <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-medium text-emerald-800">
                {profile.diet}
              </span>
              {profile.allergens.length > 0 && (
                <span className="rounded-full bg-rose-100 px-2.5 py-0.5 font-medium text-rose-800">
                  no {profile.allergens.join(", ")}
                </span>
              )}
              {profile.disliked_foods && profile.disliked_foods.length > 0 && (
                <span className="rounded-full bg-slate-200 px-2.5 py-0.5 font-medium text-slate-700">
                  skip {profile.disliked_foods.join(", ")}
                </span>
              )}
              {profile.default_budget && (
                <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-medium text-amber-800">
                  budget ₹{profile.default_budget}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              onClick={startNewChat}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
            >
              <Plus className="h-3.5 w-3.5" />
              New Chat
            </button>
            <Link
              href="/profile"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
            >
              <UserIcon className="h-3.5 w-3.5" />
              Profile & MCP
            </Link>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-medium text-slate-600 hover:bg-rose-50 hover:text-rose-700"
            >
              <LogOut className="h-3.5 w-3.5" />
              Logout
            </button>
          </div>
        </div>
      </header>

      {/* Main Split Layout */}
      <main className="mx-auto grid max-w-7xl gap-4 px-4 py-4 lg:grid-cols-12">
        <section className="lg:col-span-8">
          <ChatPanel
            messages={messages}
            streaming={streaming}
            pendingConfirmationStep={pendingConfirmationStep}
            pendingBudgetOverride={pendingBudgetOverride}
            editNotice={editNotice}
            onDismissEditNotice={() => setEditNotice(null)}
            onSend={handleSend}
            onEditMessage={handleEditMessage}
            onRetryMessage={handleRetryMessage}
            onOrderChanged={handleOrderChanged}
          />
        </section>

        <aside className="space-y-4 lg:col-span-4">
          <PreferencesPanel
            profile={profile}
            defaultOpen={
              !profile.preferences_configured &&
              orders.length === 0 &&
              messages.length === 0
            }
            onSaved={handlePreferencesSaved}
          />

          <CartPanel
            cart={cart}
            restaurantCuisine={
              cart?.restaurant_id
                ? cuisineByRestaurantId[cart.restaurant_id]
                : undefined
            }
            busy={cartBusy || streaming}
            onUpdateQty={handleUpdateQty}
            onClear={handleClearCart}
          />

          {/* Recent Orders */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-slate-500" />
                <h2 className="text-sm font-semibold text-slate-900">
                  Recent Orders
                </h2>
              </div>
              {orders.length > 0 && (
                <span className="text-[10px] text-slate-400">
                  Illustrative image
                </span>
              )}
            </div>
            {orders.length === 0 ? (
              <p className="text-xs text-slate-500">
                No past orders yet. Once you order, Genie remembers your usuals.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100 text-xs">
                {orders.slice(0, 5).map((ord) => (
                  <li key={ord.id} className="flex items-center gap-2.5 py-2.5">
                    <DishIllustration
                      dishName={ord.items[0]?.dish_name}
                      cuisine={cuisineByRestaurantId[ord.restaurant_id]}
                      size="sm"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2 font-semibold text-slate-800">
                        <span className="truncate">{ord.restaurant_name}</span>
                        <span className="shrink-0">₹{ord.total_rupees}</span>
                      </div>
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                        <span className="truncate">
                          {ord.items
                            .map((i) => `${i.quantity}x ${i.dish_name}`)
                            .join(", ")}
                        </span>
                        <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium">
                          {ord.status}
                        </span>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
