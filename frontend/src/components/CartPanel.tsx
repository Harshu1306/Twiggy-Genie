"use client";

import { useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Minus,
  Plus,
  ShieldAlert,
  ShieldCheck,
  ShoppingBag,
  Trash2,
  X,
} from "lucide-react";
import {
  type DraggedDishPayload,
  parseDraggedDish,
  TWIGGY_DISH_MIME,
} from "@/lib/dragCart";
import type { CartSummary, OrderSummary } from "@/lib/types";
import { DishIllustration } from "./DishIllustration";

export interface CartOrderPreviewState {
  confirmationId: string;
  step: 1 | 2;
  totalRupees: number;
  etaMinutes: number | null;
  deliveryAddress: string | null;
  warnings: string[];
  requiresHighValueAck: boolean;
  overrideProfileBudget: boolean;
}

export interface ReplaceCartPromptState {
  dish: DraggedDishPayload;
  currentRestaurantName: string;
}

interface CartPanelProps {
  cart: CartSummary | null;
  restaurantCuisine?: string | null;
  busy?: boolean;
  isDraggingDish?: boolean;
  cartError?: string | null;
  replacePrompt?: ReplaceCartPromptState | null;
  cartPreview?: CartOrderPreviewState | null;
  previewBudgetOverrideMessage?: string | null;
  orderPlacedNotice?: OrderSummary | null;
  onUpdateQty: (dishId: string, qty: number) => void;
  onClear: () => void;
  onDropDish?: (dish: DraggedDishPayload | null) => void;
  onDismissCartError?: () => void;
  onConfirmReplaceCart?: () => void;
  onCancelReplaceCart?: () => void;
  onOverrideBudgetAndPreview?: () => void;
  onConfirmCartOrder?: () => void;
  onDismissCartPreview?: () => void;
  onDismissOrderPlacedNotice?: () => void;
}

export function CartPanel({
  cart,
  restaurantCuisine,
  busy,
  isDraggingDish = false,
  cartError,
  replacePrompt,
  cartPreview,
  previewBudgetOverrideMessage,
  orderPlacedNotice,
  onUpdateQty,
  onClear,
  onDropDish,
  onDismissCartError,
  onConfirmReplaceCart,
  onCancelReplaceCart,
  onOverrideBudgetAndPreview,
  onConfirmCartOrder,
  onDismissCartPreview,
  onDismissOrderPlacedNotice,
}: CartPanelProps) {
  const hasItems = cart && cart.items.length > 0;
  const [isDragOver, setIsDragOver] = useState(false);
  const dragDepthRef = useRef(0);

  function handleDragEnter(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    dragDepthRef.current += 1;
    setIsDragOver(true);
  }

  function handleDragOver(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    if (!isDragOver) setIsDragOver(true);
  }

  function handleDragLeave(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setIsDragOver(false);
    }
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    dragDepthRef.current = 0;
    setIsDragOver(false);
    if (busy || !onDropDish) return;

    const raw =
      e.dataTransfer.getData(TWIGGY_DISH_MIME) ||
      e.dataTransfer.getData("text/plain");
    const parsed = parseDraggedDish(raw);
    onDropDish(parsed);
  }

  const dropHighlightClass = isDragOver
    ? "border-2 border-dashed border-[#2B2321] bg-[#FBF2C4]/45 ring-4 ring-[#F4DC6B]"
    : isDraggingDish
    ? "border-2 border-dashed border-[#2B2321]/70 bg-white ring-2 ring-[#F4DC6B]"
    : "border border-[#E6DDD0] bg-white";

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      aria-label="Live Cart drop zone"
      className={`flex flex-col rounded-3xl shadow-xs transition ${dropHighlightClass}`}
    >
      <div className="flex items-center justify-between border-b border-[#E6DDD0] px-4 py-3.5">
        <div className="flex items-center gap-2.5">
          <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-[#F4DC6B] text-[#2B2321]">
            <ShoppingBag className="h-3.5 w-3.5" />
          </span>
          <h2 className="font-display text-sm font-extrabold text-[#2B2321]">
            Live Cart
          </h2>
        </div>
        {hasItems && (
          <button
            type="button"
            disabled={busy}
            onClick={onClear}
            className="flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-[#B43B2E] hover:bg-[#FCECE9] disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </button>
        )}
      </div>

      {/* Drop target callout when dragging a suggested dish */}
      {(isDraggingDish || isDragOver) && (
        <div
          role="status"
          className="border-b border-[#E6C84F] bg-[#F4DC6B] px-4 py-2 text-center text-xs font-bold text-[#2B2321]"
        >
          {isDragOver
            ? "Release to add dish to Live Cart"
            : "Drop dish here to add to Live Cart"}
        </div>
      )}

      {/* Active Guardrails Bar */}
      {cart && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-[#E6DDD0] bg-[#FAF6EE] px-4 py-2 text-[11px]">
          <ShieldCheck className="h-3.5 w-3.5 text-[#246A47]" />
          <span className="rounded-full bg-[#EAF6EE] px-2.5 py-0.5 font-semibold text-[#246A47]">
            diet: {cart.effective_diet}
          </span>
          {cart.effective_allergens.map((a) => (
            <span
              key={a}
              className="rounded-full bg-[#FCECE9] px-2.5 py-0.5 font-semibold text-[#B43B2E]"
            >
              no {a}
            </span>
          ))}
          {cart.effective_max_budget && (
            <span className="rounded-full bg-[#FBF2C4] px-2.5 py-0.5 font-semibold text-[#8A5A00]">
              cap: ₹{cart.effective_max_budget}
            </span>
          )}
        </div>
      )}

      {/* Blocked Reason Alert (diet, allergy, budget, closed restaurant, etc.) */}
      {cartError && (
        <div
          role="alert"
          className="mx-3 mt-3 flex items-start justify-between gap-2 rounded-2xl border border-[#B43B2E]/30 bg-[#FCECE9] px-3 py-2.5 text-xs text-[#B43B2E]"
        >
          <div className="flex items-start gap-2">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="font-medium">{cartError}</span>
          </div>
          {onDismissCartError && (
            <button
              type="button"
              onClick={onDismissCartError}
              aria-label="Dismiss cart alert"
              className="rounded-lg p-0.5 hover:bg-white/60"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Different Restaurant: Replace cart? Confirmation */}
      {replacePrompt && (
        <div
          role="dialog"
          aria-label="Replace cart confirmation"
          className="mx-3 mt-3 space-y-2.5 rounded-2xl border border-[#2B2321] bg-[#FBF2C4] p-3.5 text-xs text-[#2B2321]"
        >
          <div className="flex items-center gap-1.5 font-display text-sm font-extrabold">
            <AlertTriangle className="h-4 w-4 text-[#8A5A00]" />
            <span>Replace cart?</span>
          </div>
          <p className="leading-relaxed text-[#2B2321]/90">
            Your cart has items from{" "}
            <strong>{replacePrompt.currentRestaurantName}</strong>. Adding{" "}
            <strong>{replacePrompt.dish.dishName}</strong>
            {replacePrompt.dish.restaurantName
              ? ` from ${replacePrompt.dish.restaurantName}`
              : ""}{" "}
            will clear your current cart.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onConfirmReplaceCart}
              className="btn-lift rounded-full bg-[#2B2321] px-3.5 py-1.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:opacity-50"
            >
              Replace cart
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={onCancelReplaceCart}
              className="rounded-full border border-[#2B2321]/25 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#2B2321] hover:bg-[#FAF6EE] disabled:opacity-50"
            >
              Keep current
            </button>
          </div>
        </div>
      )}

      {/* Profile default budget override prompt after add/drop */}
      {previewBudgetOverrideMessage && !cartPreview && (
        <div
          role="alert"
          className="mx-3 mt-3 space-y-2 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] p-3.5 text-xs text-[#2B2321]"
        >
          <p className="font-semibold">{previewBudgetOverrideMessage}</p>
          {onOverrideBudgetAndPreview && (
            <button
              type="button"
              disabled={busy}
              onClick={onOverrideBudgetAndPreview}
              className="btn-lift inline-flex items-center gap-1.5 rounded-full bg-[#2B2321] px-3.5 py-1.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5 text-[#F4DC6B]" />
              Override profile budget &amp; preview
            </button>
          )}
        </div>
      )}

      {/* Order placed confirmation banner */}
      {orderPlacedNotice && (
        <div
          role="status"
          className="mx-3 mt-3 flex items-start justify-between gap-2 rounded-2xl border border-[#246A47]/25 bg-[#EAF6EE] px-3.5 py-2.5 text-xs text-[#246A47]"
        >
          <div className="flex items-start gap-2">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <div className="font-bold">
                Order {orderPlacedNotice.id} placed!
              </div>
              <div className="text-[11px]">
                {orderPlacedNotice.restaurant_name} · ₹
                {orderPlacedNotice.total_rupees} · ETA{" "}
                {orderPlacedNotice.eta_minutes}m
              </div>
            </div>
          </div>
          {onDismissOrderPlacedNotice && (
            <button
              type="button"
              onClick={onDismissOrderPlacedNotice}
              aria-label="Dismiss order notice"
              className="rounded-lg p-0.5 hover:bg-white/60"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}

      {!hasItems ? (
        <div className="px-5 py-8 text-center text-xs leading-relaxed text-[#6C5F5A]">
          Your cart is empty. Ask Genie for suggestions, then drag any dish card
          here or tap <strong>Add</strong>.
        </div>
      ) : (
        <div className="divide-y divide-[#E6DDD0]">
          <div className="mt-2 flex items-center justify-between bg-[#FBF2C4]/55 px-4 py-2 text-xs">
            <span className="font-bold text-[#2B2321]">
              {cart.restaurant_name || cart.restaurant_id}
            </span>
            {cart.estimated_eta_minutes && (
              <span className="flex items-center gap-1 font-semibold text-[#2B2321]">
                <Clock className="h-3.5 w-3.5" />
                {cart.estimated_eta_minutes} min
              </span>
            )}
          </div>

          <ul className="divide-y divide-[#E6DDD0] px-4">
            {cart.items.map((item) => (
              <li
                key={item.dish_id}
                className="flex items-center justify-between gap-2.5 py-2.5"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <DishIllustration
                    dishName={item.dish_name}
                    cuisine={restaurantCuisine}
                    size="sm"
                  />
                  <div className="min-w-0">
                    <div className="truncate text-xs font-bold text-[#2B2321]">
                      {item.dish_name}
                    </div>
                    <div className="text-[11px] text-[#6C5F5A]">
                      ₹{item.unit_price} · {item.veg_type} · spice{" "}
                      {item.spice_level}/5
                    </div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <div className="flex items-center rounded-full border border-[#E6DDD0] bg-[#FAF6EE] px-1">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                      className="p-1 text-[#6C5F5A] hover:text-[#2B2321] disabled:opacity-40"
                      aria-label="Decrease quantity"
                    >
                      <Minus className="h-3 w-3" />
                    </button>
                    <span className="min-w-5 text-center text-xs font-bold text-[#2B2321]">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                      className="p-1 text-[#6C5F5A] hover:text-[#2B2321] disabled:opacity-40"
                      aria-label="Increase quantity"
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                  </div>
                  <span className="w-14 text-right text-xs font-bold text-[#2B2321]">
                    ₹{item.line_total}
                  </span>
                </div>
              </li>
            ))}
          </ul>

          <div className="px-4 py-1.5 text-[10px] text-[#8A7B74]">
            Illustrative image
          </div>

          <div className="space-y-1 bg-[#FAF6EE] px-4 py-3 text-xs">
            <div className="flex justify-between text-[#6C5F5A]">
              <span>Subtotal</span>
              <span>₹{cart.subtotal_rupees}</span>
            </div>
            <div className="flex justify-between text-[#6C5F5A]">
              <span>Delivery &amp; Taxes (inclusive)</span>
              <span>₹{cart.delivery_fee_rupees + cart.tax_rupees}</span>
            </div>
            <div className="flex justify-between border-t border-[#E6DDD0] pt-1.5 font-display text-sm font-extrabold text-[#2B2321]">
              <span>Total</span>
              <span>₹{cart.total_rupees}</span>
            </div>
          </div>

          {/* Order Preview & Explicit Confirmation Card (drop never places order) */}
          {cartPreview && (
            <div
              role="region"
              aria-label="Order preview confirmation"
              className="space-y-2.5 rounded-b-3xl bg-[#FBF2C4]/75 px-4 py-3.5 text-xs text-[#2B2321]"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-display text-xs font-extrabold uppercase tracking-wide">
                  {cartPreview.step === 2
                    ? "High-value order (> ₹2,000)"
                    : "Order Preview Ready"}
                </span>
                {cartPreview.etaMinutes && (
                  <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-bold text-[#2B2321]">
                    ~{cartPreview.etaMinutes} min
                  </span>
                )}
              </div>

              {cartPreview.deliveryAddress && (
                <p className="text-[11px] text-[#6C5F5A]">
                  Deliver to:{" "}
                  <strong className="text-[#2B2321]">
                    {cartPreview.deliveryAddress}
                  </strong>
                </p>
              )}

              {cartPreview.warnings.length > 0 && (
                <ul className="space-y-1 text-[11px] font-medium text-[#8A5A00]">
                  {cartPreview.warnings.map((w, idx) => (
                    <li key={idx}>• {w}</li>
                  ))}
                </ul>
              )}

              <p className="text-[11px] font-medium text-[#2B2321]">
                {cartPreview.step === 2
                  ? `Total is ₹${cartPreview.totalRupees}. Confirm a second time to place this high-value order.`
                  : `Total is ₹${cartPreview.totalRupees}. Confirm below to place your order.`}
              </p>

              <div className="flex flex-wrap items-center gap-2 pt-0.5">
                <button
                  type="button"
                  disabled={busy}
                  onClick={onConfirmCartOrder}
                  className="btn-lift inline-flex items-center gap-1.5 rounded-full bg-[#2B2321] px-4 py-2 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:opacity-50"
                >
                  <Check className="h-3.5 w-3.5 text-[#F4DC6B]" />
                  {cartPreview.step === 2
                    ? "Yes, confirm high-value order"
                    : "Yes, place order"}
                </button>
                {onDismissCartPreview && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={onDismissCartPreview}
                    className="rounded-full border border-[#2B2321]/20 bg-white px-3 py-2 text-xs font-semibold text-[#2B2321] hover:bg-[#FAF6EE] disabled:opacity-50"
                  >
                    Not now
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
