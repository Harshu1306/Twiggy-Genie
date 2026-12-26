import type { ToolTraceItem } from "./types";

function getString(obj: unknown, key: string): string | null {
  if (!obj || typeof obj !== "object") return null;
  const val = (obj as Record<string, unknown>)[key];
  return typeof val === "string" && val.trim() ? val.trim() : null;
}

function getNumber(obj: unknown, key: string): number | null {
  if (!obj || typeof obj !== "object") return null;
  const val = (obj as Record<string, unknown>)[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function formatFailureSummary(item: ToolTraceItem): string {
  const code = item.error_code || getString(item.result, "error_code") || "";
  const msg = getString(item.result, "message") || "";

  switch (code) {
    case "ALLERGEN_VIOLATION": {
      const m = msg.match(/restricted allergen\(s\):\s*([^.]+)/i);
      return m ? `Blocked: contains ${m[1].trim()}` : "Blocked: contains restricted allergen";
    }
    case "ALLERGEN_DATA_MISSING":
      return "Blocked: missing allergen information";
    case "DIET_VIOLATION": {
      if (/not jain/i.test(msg)) return "Blocked: not Jain-friendly";
      if (/not vegetarian/i.test(msg)) return "Blocked: not vegetarian";
      if (/eggetarian/i.test(msg)) return "Blocked: not eggetarian";
      return "Blocked: doesn't match your diet";
    }
    case "DISLIKED_FOOD_BLOCKED": {
      const m = msg.match(/\('([^']+)'\)/);
      return m
        ? `Blocked: in your "Don't recommend" list (${m[1]})`
        : 'Blocked: in your "Don\'t recommend" list';
    }
    case "RESTAURANT_CLOSED":
      return "Blocked: restaurant is closed";
    case "BUDGET_EXCEEDED": {
      const m = msg.match(/₹(\d+)/g);
      if (m && m.length >= 2) {
        return `Blocked: ${m[0]} exceeds ${m[1]} budget`;
      }
      return "Blocked: exceeds budget";
    }
    case "CART_RESTAURANT_CONFLICT":
      return "Blocked: cart already has items from another restaurant";
    case "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED":
      return "Confirmation needed: order is above ₹2,000";
    case "USER_CONFIRMATION_REQUIRED":
    case "NO_PENDING_CONFIRMATION":
      return "Blocked: waiting for your confirmation";
    case "SECOND_USER_CONFIRMATION_REQUIRED":
      return "Blocked: waiting for second confirmation (above ₹2,000)";
    case "CONFIRMATION_EXPIRED":
      return "Blocked: preview confirmation expired";
    case "CONFIRMATION_ALREADY_USED":
      return "Blocked: confirmation already used";
    case "CONFIRMATION_INVALID":
      return "Blocked: invalid confirmation";
    case "CART_CHANGED":
      return "Blocked: cart or preferences changed since preview";
    case "CART_EMPTY":
      return "Blocked: cart is empty";
    case "ORDER_NOT_CANCELLABLE":
      return "Blocked: order can no longer be cancelled";
    case "DISH_NOT_FOUND":
      return "Not found: dish does not exist";
    case "RESTAURANT_NOT_FOUND":
      return "Not found: restaurant does not exist";
    case "ORDER_NOT_FOUND":
      return "Not found: order does not exist";
    default:
      return msg ? `Blocked: ${msg}` : `Failed: ${item.name}`;
  }
}

export function formatToolTraceSummary(item: ToolTraceItem): string {
  const args = item.arguments || {};
  const res = item.result || {};

  if (item.pending) {
    switch (item.name) {
      case "search_restaurants":
        return "Searching restaurants...";
      case "get_menu": {
        const rid = getString(args, "restaurant_id");
        return rid ? `Checking menu at ${rid}...` : "Checking menu...";
      }
      case "add_to_cart":
        return args.mode === "remove" || args.quantity === 0
          ? "Removing item from cart..."
          : "Updating your cart...";
      case "view_cart":
        return "Checking your cart...";
      case "preview_order":
        return "Preparing order preview...";
      case "place_order":
        return "Placing your order...";
      case "track_order":
        return "Checking order status...";
      case "cancel_order":
        return "Cancelling order...";
      default:
        return `Running ${item.name}...`;
    }
  }

  if (item.ok === false) {
    return formatFailureSummary(item);
  }

  switch (item.name) {
    case "search_restaurants": {
      const count = getNumber(res, "count");
      const city = getString(res, "city") || getString(args, "city");
      const cuisine = getString(args, "cuisine");
      const query = getString(args, "query");
      const filterLabel = cuisine || (query ? `"${query}"` : "");
      if (count === 0) {
        return `No matching${filterLabel ? ` ${filterLabel}` : ""} restaurants found${
          city ? ` in ${city}` : ""
        }`;
      }
      const noun = count === 1 ? "restaurant" : "restaurants";
      return `Found ${count ?? ""}${filterLabel ? ` ${filterLabel}` : ""} ${noun}${
        city ? ` in ${city}` : ""
      }`.replace(/\s+/g, " ");
    }

    case "get_menu": {
      const rest = res.restaurant as Record<string, unknown> | undefined;
      const name = getString(rest, "name") || getString(args, "restaurant_id") || "restaurant";
      return `Checked the menu at ${name}`;
    }

    case "add_to_cart": {
      const mode = getString(args, "mode") || "add";
      const reqQty = getNumber(args, "quantity");
      const dishId = getString(args, "dish_id");
      const cart = res.cart as Record<string, unknown> | undefined;
      const items = Array.isArray(cart?.items)
        ? (cart.items as Record<string, unknown>[])
        : [];

      if (mode === "remove" || reqQty === 0) {
        return "Removed item from cart";
      }

      const matched = items.find((i) => i.dish_id === dishId);
      if (matched) {
        const dName = getString(matched, "dish_name") || dishId || "item";
        const unitPrice = getNumber(matched, "unit_price");
        const qty = mode === "set" ? getNumber(matched, "quantity") ?? reqQty ?? 1 : reqQty ?? 1;
        const priceAmount =
          unitPrice !== null ? unitPrice * qty : getNumber(matched, "line_total");
        const verb = mode === "set" ? "Updated cart:" : "Added";
        return `${verb} ${qty} x ${dName}${priceAmount !== null ? `, ₹${priceAmount}` : ""}`;
      }
      return `Updated cart (${dishId || "item"})`;
    }

    case "view_cart": {
      const cart = res.cart as Record<string, unknown> | undefined;
      const items = Array.isArray(cart?.items) ? cart.items : [];
      const total = getNumber(cart, "total_rupees");
      if (items.length === 0) return "Checked cart (empty)";
      const itemWord = items.length === 1 ? "item" : "items";
      return `Checked cart (${items.length} ${itemWord}${total !== null ? `, ₹${total}` : ""})`;
    }

    case "preview_order": {
      const cart = res.cart as Record<string, unknown> | undefined;
      const total = getNumber(cart, "total_rupees");
      return total !== null
        ? `Prepared order preview (₹${total})`
        : "Prepared order preview";
    }

    case "place_order": {
      const order = res.order as Record<string, unknown> | undefined;
      const orderId = getString(order, "id");
      const total = getNumber(order, "total_rupees");
      if (orderId) {
        return `Placed order ${orderId}${total !== null ? ` (₹${total})` : ""}`;
      }
      return "Placed order";
    }

    case "track_order": {
      const order = res.order as Record<string, unknown> | undefined;
      const orderId = getString(order, "id") || getString(args, "order_id");
      const status = getString(order, "status");
      if (orderId && status) {
        return `Tracked order ${orderId}: ${status.replaceAll("_", " ")}`;
      }
      return "Checked order status";
    }

    case "cancel_order": {
      const order = res.order as Record<string, unknown> | undefined;
      const orderId = getString(order, "id") || getString(args, "order_id");
      return orderId ? `Cancelled order ${orderId}` : "Cancelled order";
    }

    default:
      return `Completed ${item.name}`;
  }
}

export function formatToolDuration(ms?: number | null): string | null {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) {
    return null;
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  return `${(ms / 1000).toFixed(1)} s`;
}

export function formatToolStatus(item: ToolTraceItem): {
  label: string;
  tone: "pending" | "ok" | "blocked";
} {
  if (item.pending) {
    return { label: "Running", tone: "pending" };
  }
  if (item.ok === false) {
    return { label: "Blocked", tone: "blocked" };
  }
  return { label: "OK", tone: "ok" };
}
