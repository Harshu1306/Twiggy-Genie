import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  formatBlockedCartReason,
  isDifferentRestaurant,
  parseDraggedDish,
  serializeDraggedDish,
} from "./dragCart.ts";
import type { CartSummary } from "./types.ts";

function sampleCart(restaurantId: string | null, count = 1): CartSummary {
  return {
    restaurant_id: restaurantId,
    restaurant_name: restaurantId ? "Spice Kitchen" : null,
    restaurant_is_open: true,
    items:
      count > 0
        ? [
            {
              dish_id: "D001",
              dish_name: "Veg Dum Biryani",
              quantity: count,
              unit_price: 290,
              line_total: 290 * count,
              veg_type: "veg",
              jain_friendly: false,
              spice_level: 3,
              allergens: [],
              prep_minutes: 15,
              estimated_eta_minutes: 25,
            },
          ]
        : [],
    subtotal_rupees: count > 0 ? 290 * count : 0,
    delivery_fee_rupees: 0,
    tax_rupees: 0,
    total_rupees: count > 0 ? 290 * count : 0,
    estimated_eta_minutes: count > 0 ? 25 : null,
    effective_diet: "veg",
    effective_allergens: ["peanut"],
    effective_max_budget: null,
    cart_version: 1,
  };
}

test("serializeDraggedDish and parseDraggedDish round-trip valid dishes and ignore invalid payloads", () => {
  const encoded = serializeDraggedDish({
    dishId: "D9021",
    dishName: "Veg Dum Biryani",
    price: 290,
    restaurantId: "R902",
    restaurantName: "Nizam Biryani",
    cuisine: "Biryani",
  });
  const parsed = parseDraggedDish(encoded);
  assert.deepEqual(parsed, {
    dishId: "D9021",
    dishName: "Veg Dum Biryani",
    price: 290,
    restaurantId: "R902",
    restaurantName: "Nizam Biryani",
    cuisine: "Biryani",
  });

  assert.equal(parseDraggedDish(""), null);
  assert.equal(parseDraggedDish("not-json"), null);
  assert.equal(parseDraggedDish(JSON.stringify({ dishId: "", dishName: "X" })), null);
});

test("isDifferentRestaurant detects cross-restaurant drops accurately", () => {
  assert.equal(
    isDifferentRestaurant(sampleCart(null, 0), {
      restaurantId: "R002",
      restaurantName: "Other Place",
    }),
    false
  );
  assert.equal(
    isDifferentRestaurant(sampleCart("R001", 1), {
      restaurantId: "R001",
      restaurantName: "Spice Kitchen",
    }),
    false
  );
  assert.equal(
    isDifferentRestaurant(sampleCart("R001", 1), {
      restaurantId: "R002",
      restaurantName: "Other Place",
    }),
    true
  );
});

test("formatBlockedCartReason preserves backend reason and provides clear fallbacks", () => {
  assert.equal(
    formatBlockedCartReason("ALLERGEN_BLOCKED", "Blocked: contains peanut"),
    "Blocked: contains peanut"
  );
  assert.ok(
    formatBlockedCartReason("RESTAURANT_CLOSED", "").toLowerCase().includes("closed")
  );
  assert.ok(
    formatBlockedCartReason("BUDGET_EXCEEDED", "").toLowerCase().includes("budget")
  );
});

test("auth redesign uses warm cream, #F4DC6B yellow band, #2B2321 brown, true facts, original SVG rider, and reduced-motion", () => {
  const layoutSrc = fs.readFileSync(
    path.resolve("src/components/AuthShowcaseLayout.tsx"),
    "utf8"
  );
  assert.ok(layoutSrc.includes("Food ordering,"));
  assert.ok(layoutSrc.includes("just ask"));
  assert.ok(layoutSrc.includes("#F4DC6B"));
  assert.ok(layoutSrc.includes("#2B2321"));
  assert.ok(layoutSrc.includes('"6"'));
  assert.ok(layoutSrc.includes('"120"'));
  assert.ok(layoutSrc.includes('"3,000"'));
  assert.ok(layoutSrc.includes("DeliveryRiderIllustration"));
  assert.ok(layoutSrc.includes("RotatingPizzaBadge"));

  const riderSrc = fs.readFileSync(
    path.resolve("src/components/DeliveryRiderIllustration.tsx"),
    "utf8"
  );
  const withoutXmlns = riderSrc.replaceAll('xmlns="http://www.w3.org/2000/svg"', "");
  assert.ok(!withoutXmlns.includes("http://"), "No external URLs in rider SVG");
  assert.ok(!withoutXmlns.includes("https://"), "No external URLs in rider SVG");
  assert.ok(riderSrc.includes("animate-rider-slide"));
  assert.ok(riderSrc.includes("animate-rider-float"));
  assert.ok(riderSrc.includes("animate-badge-spin"));

  const cssSrc = fs.readFileSync(path.resolve("src/app/globals.css"), "utf8");
  assert.ok(cssSrc.includes("prefers-reduced-motion: reduce"));
  assert.ok(cssSrc.includes("#f4dc6b") || cssSrc.includes("#F4DC6B"));
  assert.ok(cssSrc.includes("#2b2321") || cssSrc.includes("#2B2321"));
  assert.ok(cssSrc.includes("btn-lift"));
});

test("drag-to-cart and Add button use existing cart/preview APIs, prompt Replace cart?, and never place order on drop", () => {
  const chatSrc = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  assert.ok(chatSrc.includes("draggable={canInteract}"));
  assert.ok(chatSrc.includes("TWIGGY_DISH_MIME"));
  assert.ok(chatSrc.includes("onAddDish(payload)"));
  assert.ok(chatSrc.includes("Add ${dish.dishName} to cart"));

  const cartSrc = fs.readFileSync(
    path.resolve("src/components/CartPanel.tsx"),
    "utf8"
  );
  assert.ok(cartSrc.includes("onDragOver={handleDragOver}"));
  assert.ok(cartSrc.includes("onDrop={handleDrop}"));
  assert.ok(cartSrc.includes("Replace cart?"));
  assert.ok(cartSrc.includes("Order Preview Ready"));
  assert.ok(cartSrc.includes("Yes, place order"));
  assert.ok(cartSrc.includes("Yes, confirm high-value order"));

  const pageSrc = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  assert.ok(pageSrc.includes("addToCart("));
  assert.ok(pageSrc.includes("previewOrder("));
  assert.ok(pageSrc.includes("CART_RESTAURANT_CONFLICT"));
  assert.ok(pageSrc.includes("handleConfirmCartOrder"));
  assert.ok(pageSrc.includes("HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"));

  // Ensure handleAddDishToCart and handleDropDish never call placeOrder
  const addFnStart = pageSrc.indexOf("async function handleAddDishToCart");
  const confirmFnStart = pageSrc.indexOf("async function handleConfirmCartOrder");
  assert.ok(addFnStart > 0 && confirmFnStart > addFnStart);
  const addAndDropSlice = pageSrc.slice(addFnStart, confirmFnStart);
  assert.ok(
    !addAndDropSlice.includes("placeOrder("),
    "Adding or dropping a dish must never place an order"
  );
});
