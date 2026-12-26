"use client";

import { useEffect, useState } from "react";
import { Check, Clock, Package, XCircle } from "lucide-react";
import { cancelOrder, subscribeOrderEvents } from "@/lib/api";
import type { OrderStatus, OrderSummary } from "@/lib/types";
import { DishIllustration } from "./DishIllustration";

const STEPS: { key: OrderStatus; label: string }[] = [
  { key: "PLACED", label: "Placed" },
  { key: "ACCEPTED", label: "Accepted" },
  { key: "PREPARING", label: "Preparing" },
  { key: "OUT_FOR_DELIVERY", label: "On the way" },
  { key: "DELIVERED", label: "Delivered" },
];

export function OrderTracker({
  initialOrder,
  onOrderChanged,
}: {
  initialOrder: OrderSummary;
  onOrderChanged?: (order: OrderSummary) => void;
}) {
  const [order, setOrder] = useState<OrderSummary>(initialOrder);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setOrder(initialOrder);
  }, [initialOrder]);

  useEffect(() => {
    if (order.status === "DELIVERED" || order.status === "CANCELLED") {
      return;
    }
    const unsub = subscribeOrderEvents(order.id, (updated) => {
      setOrder(updated);
      onOrderChanged?.(updated);
    });
    return unsub;
  }, [order.id, order.status, onOrderChanged]);

  const activeIdx = STEPS.findIndex((s) => s.key === order.status);
  const isCancelled = order.status === "CANCELLED";

  async function handleCancel() {
    setCancelling(true);
    setError(null);
    try {
      const res = await cancelOrder(order.id);
      if (res.order) {
        setOrder(res.order);
        onOrderChanged?.(res.order);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to cancel order");
    } finally {
      setCancelling(false);
    }
  }

  return (
    <div className="mt-3 rounded-xl border border-orange-200 bg-gradient-to-br from-orange-50/80 to-white p-3.5 text-xs shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Package className="h-4 w-4 text-orange-600" />
          <span className="font-semibold text-slate-900">
            Live Order {order.id}
          </span>
          <span
            className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
              isCancelled
                ? "bg-rose-100 text-rose-700"
                : order.status === "DELIVERED"
                ? "bg-emerald-100 text-emerald-700"
                : "bg-orange-100 text-orange-800"
            }`}
          >
            {order.status.replaceAll("_", " ")}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1 text-slate-600">
            <Clock className="h-3.5 w-3.5" />
            ETA {order.eta_minutes}m · ₹{order.total_rupees}
          </span>
          {order.can_cancel && (
            <button
              type="button"
              disabled={cancelling}
              onClick={handleCancel}
              className="flex items-center gap-1 rounded-md border border-rose-200 bg-white px-2 py-1 text-[11px] font-medium text-rose-600 hover:bg-rose-50 disabled:opacity-50"
            >
              <XCircle className="h-3.5 w-3.5" />
              {cancelling ? "Cancelling..." : "Cancel"}
            </button>
          )}
        </div>
      </div>

      <div className="mt-2 flex items-center gap-2.5">
        <DishIllustration
          dishName={order.items[0]?.dish_name}
          size="sm"
        />
        <div className="min-w-0 text-[11px] text-slate-600">
          <div className="truncate font-medium text-slate-800">
            {order.items
              .map((i) => `${i.quantity}x ${i.dish_name}`)
              .join(", ")}
          </div>
          <div className="truncate">
            {order.restaurant_name} → {order.delivery_address}
          </div>
          <div className="text-[10px] text-slate-400">Illustrative image</div>
        </div>
      </div>

      {!isCancelled && (
        <div className="mt-3 grid grid-cols-5 gap-1">
          {STEPS.map((step, idx) => {
            const done = idx <= activeIdx;
            return (
              <div key={step.key} className="flex flex-col items-center gap-1">
                <div
                  className={`flex h-5 w-5 items-center justify-center rounded-full border text-[10px] font-bold ${
                    done
                      ? "border-emerald-500 bg-emerald-500 text-white"
                      : "border-slate-300 bg-white text-slate-400"
                  }`}
                >
                  {done ? <Check className="h-3 w-3" /> : idx + 1}
                </div>
                <span
                  className={`text-center text-[10px] leading-tight ${
                    done ? "font-semibold text-slate-800" : "text-slate-400"
                  }`}
                >
                  {step.label}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {error && (
        <div className="mt-2 rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">
          {error}
        </div>
      )}
    </div>
  );
}
