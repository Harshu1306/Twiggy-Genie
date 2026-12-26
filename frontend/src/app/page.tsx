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
import {
  CartPanel,
  type CartOrderPreviewState,
  type ReplaceCartPromptState,
} from "@/components/CartPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { DishIllustration } from "@/components/DishIllustration";
import { PreferencesPanel } from "@/components/PreferencesPanel";
import {
  addToCart,
  ApiError,
  clearCart,
  clearStoredToken,
  createChatSession,
  editChatMessageStream,
  getCart,
  getProfile,
  getStoredToken,
  listOrders,
  placeOrder,
  previewOrder,
  sendChatMessageStream,
  type StreamCallbacks,
  updateCartItemQty,
} from "@/lib/api";
import {
  type DraggedDishPayload,
  formatBlockedCartReason,
} from "@/lib/dragCart";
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
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [cartBusy, setCartBusy] = useState(false);
  const [pendingConfirmationStep, setPendingConfirmationStep] = useState(0);
  const [pendingBudgetOverride, setPendingBudgetOverride] = useState(false);
  const [editNotice, setEditNotice] = useState<string | null>(null);
  const [cuisineByRestaurantId, setCuisineByRestaurantId] = useState<
    Record<string, string>
  >({});

  // Drag-to-Cart & Live Cart preview state (drop never auto-places an order)
  const [draggingDish, setDraggingDish] = useState<DraggedDishPayload | null>(
    null
  );
  const [cartError, setCartError] = useState<string | null>(null);
  const [replacePrompt, setReplacePrompt] =
    useState<ReplaceCartPromptState | null>(null);
  const [cartPreview, setCartPreview] = useState<CartOrderPreviewState | null>(
    null
  );
  const [previewBudgetOverrideMessage, setPreviewBudgetOverrideMessage] =
    useState<string | null>(null);
  const [orderPlacedNotice, setOrderPlacedNotice] =
    useState<OrderSummary | null>(null);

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

  function clearCartFlowState() {
    setCartPreview(null);
    setPreviewBudgetOverrideMessage(null);
    setReplacePrompt(null);
    setCartError(null);
  }

  async function startNewChat() {
    if (streaming) return;
    const sess = await createChatSession();
    setSessionId(sess.id);
    setMessages([]);
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
    setEditNotice(null);
    setStatusMessage(null);
    clearCartFlowState();
    try {
      const cartRes = await getCart();
      setCart(cartRes.cart);
    } catch {
      // Keep current cart UI state if refresh fails
    }
  }

  async function runCartPreview(overrideProfileBudget = false) {
    setCartPreview(null);
    setPreviewBudgetOverrideMessage(null);
    try {
      const pv = await previewOrder({
        override_profile_budget: overrideProfileBudget,
      });
      if (pv.cart) {
        setCart(pv.cart);
      }
      if (pv.ok && pv.confirmation_id && pv.cart) {
        setCartPreview({
          confirmationId: pv.confirmation_id,
          step: 1,
          totalRupees: pv.cart.total_rupees,
          etaMinutes: pv.cart.estimated_eta_minutes,
          deliveryAddress: pv.delivery_address,
          warnings: pv.warnings || [],
          requiresHighValueAck: pv.requires_high_value_ack,
          overrideProfileBudget,
        });
      }
    } catch (err) {
      if (err instanceof ApiError) {
        if (
          err.errorCode === "BUDGET_EXCEEDED" &&
          err.extra.exceeds_profile_budget === true
        ) {
          setPreviewBudgetOverrideMessage(err.message);
        } else {
          setCartError(formatBlockedCartReason(err.errorCode, err.message));
        }
      } else {
        setCartError(
          err instanceof Error ? err.message : "Could not prepare order preview."
        );
      }
    }
  }

  async function handleAddDishToCart(
    dish: DraggedDishPayload,
    replaceCartFlag = false
  ) {
    if (cartBusy || streaming) return;
    setCartBusy(true);
    setCartError(null);
    setOrderPlacedNotice(null);
    setCartPreview(null);
    setPreviewBudgetOverrideMessage(null);
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);

    try {
      const res = await addToCart({
        dish_id: dish.dishId,
        quantity: 1,
        mode: "add",
        replace_cart: replaceCartFlag,
      });
      setCart(res.cart);
      setReplacePrompt(null);
      if (res.cart.restaurant_id && dish.cuisine) {
        const rid = res.cart.restaurant_id;
        const c = dish.cuisine;
        setCuisineByRestaurantId((prev) => ({ ...prev, [rid]: c }));
      }
      // Always show an Order Preview & ask for confirmation after adding — never auto-place!
      await runCartPreview(false);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.errorCode === "CART_RESTAURANT_CONFLICT" && !replaceCartFlag) {
          setReplacePrompt({
            dish,
            currentRestaurantName:
              cart?.restaurant_name ||
              cart?.restaurant_id ||
              "another restaurant",
          });
        } else {
          setCartError(formatBlockedCartReason(err.errorCode, err.message));
        }
      } else {
        setCartError(
          err instanceof Error ? err.message : "Unable to add dish to cart."
        );
      }
    } finally {
      setCartBusy(false);
      setDraggingDish(null);
    }
  }

  function handleDropDish(parsed: DraggedDishPayload | null) {
    const target = parsed || draggingDish;
    setDraggingDish(null);
    if (!target) return;
    void handleAddDishToCart(target, false);
  }

  async function handleConfirmReplaceCart() {
    if (!replacePrompt) return;
    const dish = replacePrompt.dish;
    await handleAddDishToCart(dish, true);
  }

  async function handleOverrideBudgetAndPreview() {
    setCartBusy(true);
    setCartError(null);
    try {
      await runCartPreview(true);
    } finally {
      setCartBusy(false);
    }
  }

  async function handleConfirmCartOrder() {
    if (!cartPreview || cartBusy || streaming) return;
    setCartBusy(true);
    setCartError(null);
    try {
      const res = await placeOrder({
        confirmation_id: cartPreview.confirmationId,
        override_profile_budget: cartPreview.overrideProfileBudget,
      });
      if (
        !res.ok &&
        res.error_code === "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED" &&
        res.second_confirmation_id
      ) {
        setCartPreview({
          ...cartPreview,
          confirmationId: res.second_confirmation_id,
          step: 2,
          warnings: res.message ? [res.message] : cartPreview.warnings,
        });
      } else if (res.ok && res.order) {
        handleOrderChanged(res.order);
        setOrderPlacedNotice(res.order);
        clearCartFlowState();
        const freshCart = await getCart();
        setCart(freshCart.cart);
      } else {
        setCartPreview(null);
        setCartError(res.message || "Could not place order.");
      }
    } catch (err) {
      setCartPreview(null);
      if (err instanceof ApiError) {
        setCartError(formatBlockedCartReason(err.errorCode, err.message));
      } else {
        setCartError(
          err instanceof Error ? err.message : "Could not place order."
        );
      }
    } finally {
      setCartBusy(false);
    }
  }

  async function handleUpdateQty(dishId: string, qty: number) {
    setCartBusy(true);
    clearCartFlowState();
    try {
      const res = await updateCartItemQty(dishId, qty);
      setCart(res.cart);
      setPendingConfirmationStep(0);
    } catch (err) {
      if (err instanceof ApiError) {
        setCartError(formatBlockedCartReason(err.errorCode, err.message));
      }
    } finally {
      setCartBusy(false);
    }
  }

  async function handleClearCart() {
    setCartBusy(true);
    clearCartFlowState();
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
      onStatus(msg) {
        setStatusMessage(msg);
      },
      onToolCall(tc) {
        setStatusMessage(null);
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
        setStatusMessage(null);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, content: m.content + chunk } : m
          )
        );
      },
      onDone(payload) {
        setStatusMessage(null);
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
                  suggested_dishes:
                    payload.suggested_dishes || m.suggested_dishes,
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
        setStatusMessage(null);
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
    clearCartFlowState();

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
      setStatusMessage(null);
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
      setStatusMessage(null);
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

    setMessages((prev) => [
      ...prev.slice(0, targetIdx),
      { id: tempUserMsgId, role: "user", content: newText },
      { id: assistantMsgId, role: "assistant", content: "", tool_calls: [] },
    ]);
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
    clearCartFlowState();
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
      setStatusMessage(null);
    }
  }

  function handlePreferencesSaved(updated: ProfileUpdateResponse) {
    setProfile(updated);
    if (updated.cart) {
      setCart(updated.cart);
    }
    setPendingConfirmationStep(0);
    setPendingBudgetOverride(false);
    clearCartFlowState();
  }

  function handleLogout() {
    clearStoredToken();
    router.replace("/login");
  }

  if (!profile) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAF6EE] text-sm font-medium text-[#6C5F5A]">
        Loading Twiggy Genie...
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#FAF6EE] text-[#2B2321]">
      {/* Bright yellow top brand accent strip */}
      <div className="h-1.5 w-full bg-[#F4DC6B]" />

      {/* Top Bar */}
      <header className="sticky top-0 z-10 border-b border-[#E6DDD0] bg-[#FFFDF8]/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#F4DC6B] text-[#2B2321]">
                <Sparkles className="h-4 w-4" />
              </div>
              <span className="font-display text-base font-extrabold text-[#2B2321]">
                Twiggy Genie
              </span>
            </div>
            <div className="hidden items-center gap-1.5 text-xs md:flex">
              <span className="rounded-full bg-[#FAF6EE] px-2.5 py-0.5 font-semibold text-[#2B2321] ring-1 ring-[#E6DDD0]">
                {profile.city}
              </span>
              <span className="rounded-full bg-[#EAF6EE] px-2.5 py-0.5 font-semibold text-[#246A47]">
                {profile.diet}
              </span>
              {profile.allergens.length > 0 && (
                <span className="rounded-full bg-[#FCECE9] px-2.5 py-0.5 font-semibold text-[#B43B2E]">
                  no {profile.allergens.join(", ")}
                </span>
              )}
              {profile.disliked_foods && profile.disliked_foods.length > 0 && (
                <span className="rounded-full bg-[#F3ECDC] px-2.5 py-0.5 font-semibold text-[#2B2321]">
                  skip {profile.disliked_foods.join(", ")}
                </span>
              )}
              {profile.default_budget && (
                <span className="rounded-full bg-[#FBF2C4] px-2.5 py-0.5 font-semibold text-[#8A5A00]">
                  budget ₹{profile.default_budget}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              onClick={startNewChat}
              className="btn-lift inline-flex items-center gap-1 rounded-full border border-[#E6DDD0] bg-white px-3 py-1.5 font-bold text-[#2B2321] hover:bg-[#FBF2C4]"
            >
              <Plus className="h-3.5 w-3.5" />
              New Chat
            </button>
            <Link
              href="/profile"
              className="btn-lift inline-flex items-center gap-1 rounded-full border border-[#E6DDD0] bg-white px-3 py-1.5 font-bold text-[#2B2321] hover:bg-[#FAF6EE]"
            >
              <UserIcon className="h-3.5 w-3.5" />
              Profile &amp; MCP
            </Link>
            <button
              type="button"
              onClick={handleLogout}
              className="btn-lift inline-flex items-center gap-1 rounded-full bg-[#2B2321] px-3 py-1.5 font-bold text-[#FAF6EE] hover:bg-[#3F3431]"
            >
              <LogOut className="h-3.5 w-3.5 text-[#F4DC6B]" />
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
            cartBusy={cartBusy}
            statusMessage={statusMessage}
            pendingConfirmationStep={pendingConfirmationStep}
            pendingBudgetOverride={pendingBudgetOverride}
            editNotice={editNotice}
            onDismissEditNotice={() => setEditNotice(null)}
            onSend={handleSend}
            onEditMessage={handleEditMessage}
            onRetryMessage={handleRetryMessage}
            onOrderChanged={handleOrderChanged}
            onAddDish={(dish) => void handleAddDishToCart(dish, false)}
            onDishDragStart={(dish) => setDraggingDish(dish)}
            onDishDragEnd={() => setDraggingDish(null)}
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
            isDraggingDish={draggingDish !== null}
            cartError={cartError}
            replacePrompt={replacePrompt}
            cartPreview={cartPreview}
            previewBudgetOverrideMessage={previewBudgetOverrideMessage}
            orderPlacedNotice={orderPlacedNotice}
            onUpdateQty={handleUpdateQty}
            onClear={handleClearCart}
            onDropDish={handleDropDish}
            onDismissCartError={() => setCartError(null)}
            onConfirmReplaceCart={() => void handleConfirmReplaceCart()}
            onCancelReplaceCart={() => setReplacePrompt(null)}
            onOverrideBudgetAndPreview={() =>
              void handleOverrideBudgetAndPreview()
            }
            onConfirmCartOrder={() => void handleConfirmCartOrder()}
            onDismissCartPreview={() => setCartPreview(null)}
            onDismissOrderPlacedNotice={() => setOrderPlacedNotice(null)}
          />

          {/* Recent Orders */}
          <div className="rounded-3xl border border-[#E6DDD0] bg-white p-4 shadow-xs">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-[#FAF6EE] text-[#2B2321]">
                  <History className="h-3.5 w-3.5" />
                </span>
                <h2 className="font-display text-sm font-extrabold text-[#2B2321]">
                  Recent Orders
                </h2>
              </div>
              {orders.length > 0 && (
                <span className="text-[10px] text-[#8A7B74]">
                  Illustrative image
                </span>
              )}
            </div>
            {orders.length === 0 ? (
              <p className="text-xs text-[#6C5F5A]">
                No past orders yet. Once you order, Genie remembers your usuals.
              </p>
            ) : (
              <ul className="divide-y divide-[#E6DDD0] text-xs">
                {orders.slice(0, 5).map((ord) => (
                  <li key={ord.id} className="flex items-center gap-2.5 py-2.5">
                    <DishIllustration
                      dishName={ord.items[0]?.dish_name}
                      cuisine={cuisineByRestaurantId[ord.restaurant_id]}
                      size="sm"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2 font-bold text-[#2B2321]">
                        <span className="truncate">{ord.restaurant_name}</span>
                        <span className="shrink-0">₹{ord.total_rupees}</span>
                      </div>
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-[#6C5F5A]">
                        <span className="truncate">
                          {ord.items
                            .map((i) => `${i.quantity}x ${i.dish_name}`)
                            .join(", ")}
                        </span>
                        <span className="shrink-0 rounded-full bg-[#FBF2C4] px-2 py-0.5 text-[10px] font-bold text-[#2B2321]">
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
