"use client";

import { Clock, Minus, Plus, ShieldCheck, ShoppingBag, Trash2 } from "lucide-react";
import type { CartSummary } from "@/lib/types";
import { DishIllustration } from "./DishIllustration";

interface CartPanelProps {
  cart: CartSummary | null;
  restaurantCuisine?: string | null;
  busy?: boolean;
  onUpdateQty: (dishId: string, qty: number) => void;
  onClear: () => void;
}

export function CartPanel({
  cart,
  restaurantCuisine,
  busy,
  onUpdateQty,
  onClear,
}: CartPanelProps) {
  const hasItems = cart && cart.items.length > 0;

  return (
    <div className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-orange-600" />
          <h2 className="text-sm font-semibold text-slate-900">Live Cart</h2>
        </div>
        {hasItems && (
          <button
            type="button"
            disabled={busy}
            onClick={onClear}
            className="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-rose-600 hover:bg-rose-50 disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </button>
        )}
      </div>

      {/* Active Guardrails Bar */}
      {cart && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-100 bg-slate-50/70 px-4 py-2 text-[11px]">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 font-medium text-emerald-800">
            diet: {cart.effective_diet}
          </span>
          {cart.effective_allergens.map((a) => (
            <span
              key={a}
              className="rounded-full bg-rose-100 px-2 py-0.5 font-medium text-rose-800"
            >
              no {a}
            </span>
          ))}
          {cart.effective_max_budget && (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800">
              cap: ₹{cart.effective_max_budget}
            </span>
          )}
        </div>
      )}

      {!hasItems ? (
        <div className="px-4 py-8 text-center text-xs text-slate-500">
          Your cart is empty. Ask Genie for something tasty and items will appear
          here live as MCP tools run.
        </div>
      ) : (
        <div className="divide-y divide-slate-100">
          <div className="flex items-center justify-between bg-orange-50/50 px-4 py-2 text-xs">
            <span className="font-semibold text-slate-800">
              {cart.restaurant_name || cart.restaurant_id}
            </span>
            {cart.estimated_eta_minutes && (
              <span className="flex items-center gap-1 font-medium text-orange-700">
                <Clock className="h-3.5 w-3.5" />
                {cart.estimated_eta_minutes} min
              </span>
            )}
          </div>

          <ul className="divide-y divide-slate-100 px-4">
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
                    <div className="truncate text-xs font-medium text-slate-900">
                      {item.dish_name}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      ₹{item.unit_price} · {item.veg_type} · spice {item.spice_level}/5
                    </div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <div className="flex items-center rounded-lg border border-slate-200 bg-slate-50">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                      className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-40"
                      aria-label="Decrease quantity"
                    >
                      <Minus className="h-3 w-3" />
                    </button>
                    <span className="min-w-5 text-center text-xs font-semibold text-slate-800">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                      className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-40"
                      aria-label="Increase quantity"
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                  </div>
                  <span className="w-14 text-right text-xs font-semibold text-slate-900">
                    ₹{item.line_total}
                  </span>
                </div>
              </li>
            ))}
          </ul>

          <div className="px-4 py-1.5 text-[10px] text-slate-400">
            Illustrative image
          </div>

          <div className="space-y-1 bg-slate-50/70 px-4 py-3 text-xs">
            <div className="flex justify-between text-slate-500">
              <span>Subtotal</span>
              <span>₹{cart.subtotal_rupees}</span>
            </div>
            <div className="flex justify-between text-slate-500">
              <span>Delivery & Taxes (inclusive)</span>
              <span>₹{cart.delivery_fee_rupees + cart.tax_rupees}</span>
            </div>
            <div className="flex justify-between border-t border-slate-200 pt-1.5 text-sm font-bold text-slate-900">
              <span>Total</span>
              <span>₹{cart.total_rupees}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
