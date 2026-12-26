import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  formatToolDuration,
  formatToolStatus,
  formatToolTraceSummary,
} from "./toolTraceSummary.ts";

test("formats readable one-line summaries for menu, cart, preview, and order steps", () => {
  assert.equal(
    formatToolTraceSummary({
      name: "get_menu",
      arguments: { restaurant_id: "R109" },
      ok: true,
      result: { ok: true, restaurant: { id: "R109", name: "Urban Junction 109" } },
    }),
    "Checked the menu at Urban Junction 109"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "add_to_cart",
      arguments: { dish_id: "D2701", quantity: 1 },
      ok: true,
      result: {
        ok: true,
        cart: {
          items: [
            {
              dish_id: "D2701",
              dish_name: "Vada Pav (Large)",
              quantity: 1,
              unit_price: 92,
              line_total: 92,
            },
          ],
        },
      },
    }),
    "Added 1 x Vada Pav (Large), ₹92"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "preview_order",
      arguments: {},
      ok: true,
      result: { ok: true, cart: { total_rupees: 207 } },
    }),
    "Prepared order preview (₹207)"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "search_restaurants",
      arguments: { cuisine: "South Indian" },
      ok: true,
      result: { ok: true, city: "Bengaluru", count: 4 },
    }),
    "Found 4 South Indian restaurants in Bengaluru"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "place_order",
      arguments: { confirmation_id: "conf_123" },
      ok: true,
      result: { ok: true, order: { id: "ORD-ABC123", total_rupees: 343 } },
    }),
    "Placed order ORD-ABC123 (₹343)"
  );
});

test("formats clear human-readable failure summaries for blocked tool calls", () => {
  assert.equal(
    formatToolTraceSummary({
      name: "add_to_cart",
      arguments: { dish_id: "D0010", quantity: 1 },
      ok: false,
      error_code: "ALLERGEN_VIOLATION",
      result: {
        ok: false,
        error_code: "ALLERGEN_VIOLATION",
        message: "Dish 'Peanut Chutney' (D0010) contains restricted allergen(s): peanut.",
      },
    }),
    "Blocked: contains peanut"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "add_to_cart",
      arguments: { dish_id: "D0020", quantity: 1 },
      ok: false,
      error_code: "DISLIKED_FOOD_BLOCKED",
      result: {
        ok: false,
        error_code: "DISLIKED_FOOD_BLOCKED",
        message: "Dish 'Kadai Paneer' (D0020) matches your 'Don't recommend' list ('paneer').",
      },
    }),
    "Blocked: in your \"Don't recommend\" list (paneer)"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "preview_order",
      arguments: {},
      ok: false,
      error_code: "BUDGET_EXCEEDED",
      result: {
        ok: false,
        error_code: "BUDGET_EXCEEDED",
        message: "Order total ₹686 exceeds your profile default budget of ₹400.",
      },
    }),
    "Blocked: ₹686 exceeds ₹400 budget"
  );

  assert.equal(
    formatToolTraceSummary({
      name: "place_order",
      arguments: { confirmation_id: "conf_1" },
      ok: false,
      error_code: "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED",
      result: { ok: false, error_code: "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED" },
    }),
    "Confirmation needed: order is above ₹2,000"
  );
});

test("ToolTrace shows readable summary, status, duration, and keeps raw JSON behind View details", () => {
  assert.equal(formatToolDuration(42.4), "42 ms");
  assert.equal(formatToolDuration(1250), "1.3 s");
  assert.equal(formatToolDuration(undefined), null);

  assert.deepEqual(
    formatToolStatus({ name: "get_menu", arguments: {}, pending: true }),
    { label: "Running", tone: "pending" }
  );
  assert.deepEqual(
    formatToolStatus({ name: "get_menu", arguments: {}, ok: true }),
    { label: "OK", tone: "ok" }
  );
  assert.deepEqual(
    formatToolStatus({ name: "add_to_cart", arguments: {}, ok: false }),
    { label: "Blocked", tone: "blocked" }
  );

  const src = fs.readFileSync(
    path.resolve("src/components/ToolTrace.tsx"),
    "utf8"
  );
  assert.ok(src.includes("View details"));
  assert.ok(src.includes("Hide details"));
  assert.ok(src.includes("formatToolTraceSummary"));
  assert.ok(src.includes("formatToolStatus"));
  assert.ok(src.includes("formatToolDuration"));
});
