import type { CartSummary } from "./types";

export const TWIGGY_DISH_MIME = "application/x-twiggy-dish";

export interface DraggedDishPayload {
  dishId: string;
  dishName: string;
  price: number;
  restaurantId?: string;
  restaurantName?: string;
  cuisine?: string;
}

export function serializeDraggedDish(dish: DraggedDishPayload): string {
  return JSON.stringify({
    dishId: dish.dishId,
    dishName: dish.dishName,
    price: dish.price,
    restaurantId: dish.restaurantId,
    restaurantName: dish.restaurantName,
    cuisine: dish.cuisine,
  });
}

export function parseDraggedDish(raw: string | null | undefined): DraggedDishPayload | null {
  if (!raw || !raw.trim()) return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (
      typeof parsed.dishId !== "string" ||
      !parsed.dishId.trim() ||
      typeof parsed.dishName !== "string" ||
      !parsed.dishName.trim()
    ) {
      return null;
    }
    return {
      dishId: parsed.dishId.trim(),
      dishName: parsed.dishName.trim(),
      price: typeof parsed.price === "number" ? parsed.price : 0,
      restaurantId:
        typeof parsed.restaurantId === "string" ? parsed.restaurantId : undefined,
      restaurantName:
        typeof parsed.restaurantName === "string"
          ? parsed.restaurantName
          : undefined,
      cuisine: typeof parsed.cuisine === "string" ? parsed.cuisine : undefined,
    };
  } catch {
    return null;
  }
}

export function isDifferentRestaurant(
  cart: CartSummary | null,
  dish: Pick<DraggedDishPayload, "restaurantId" | "restaurantName">
): boolean {
  if (!cart || cart.items.length === 0) return false;
  if (cart.restaurant_id && dish.restaurantId) {
    return cart.restaurant_id !== dish.restaurantId;
  }
  if (cart.restaurant_name && dish.restaurantName) {
    return (
      cart.restaurant_name.trim().toLowerCase() !==
      dish.restaurantName.trim().toLowerCase()
    );
  }
  return false;
}

export function formatBlockedCartReason(
  errorCode: string | null | undefined,
  message: string
): string {
  const clean = (message || "").trim();
  if (clean) return clean;
  switch (errorCode) {
    case "ALLERGEN_BLOCKED":
      return "Blocked: this dish contains an allergen from your profile.";
    case "ALLERGEN_DATA_MISSING":
      return "Blocked: allergen information is missing for this dish.";
    case "DIET_VIOLATION":
      return "Blocked: this dish does not match your dietary preference.";
    case "DISLIKED_FOOD_BLOCKED":
      return "Blocked: this dish matches a food on your Don't recommend list.";
    case "RESTAURANT_CLOSED":
      return "Blocked: this restaurant is currently closed.";
    case "BUDGET_EXCEEDED":
      return "Blocked: this cart exceeds your active budget limit.";
    default:
      return "Unable to add this dish to your cart.";
  }
}
