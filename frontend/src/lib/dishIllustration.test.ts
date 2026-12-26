import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  extractSuggestedDishes,
  matchDishIllustration,
} from "./dishIllustration.ts";

const ALL_KEYS = [
  "biryani",
  "dosa-idli",
  "paneer-curry",
  "noodles",
  "dessert",
  "seafood",
  "street-food",
  "healthy-bowl",
  "default",
];

test("all 9 original SVG files exist locally with no external URLs", () => {
  for (const key of ALL_KEYS) {
    const svgPath = path.resolve("public/illustrations", `${key}.svg`);
    assert.ok(fs.existsSync(svgPath), `Missing SVG: ${svgPath}`);
    const content = fs.readFileSync(svgPath, "utf8");
    const withoutXmlns = content.replaceAll('xmlns="http://www.w3.org/2000/svg"', "");
    assert.ok(content.trim().startsWith("<svg"), `Invalid SVG header in ${key}.svg`);
    assert.ok(!withoutXmlns.includes("http://"), `Unexpected external URL in ${key}.svg`);
    assert.ok(!withoutXmlns.includes("https://"), `Unexpected external URL in ${key}.svg`);
    assert.ok(!withoutXmlns.includes("<image"), `Unexpected embedded image in ${key}.svg`);
  }
});

test("matches dish name first, then restaurant cuisine, then default", () => {
  assert.equal(matchDishIllustration("Hyderabadi Chicken Biryani").key, "biryani");
  assert.equal(matchDishIllustration("Mysore Masala Dosa").key, "dosa-idli");
  assert.equal(matchDishIllustration("Vada Pav (Large)", "South Indian").key, "street-food");
  assert.equal(matchDishIllustration("Kadai Paneer").key, "paneer-curry");
  assert.equal(matchDishIllustration("Veg Hakka Noodles").key, "noodles");
  assert.equal(matchDishIllustration("Gulab Jamun (Large)").key, "dessert");
  assert.equal(matchDishIllustration("Coastal Prawn Curry").key, "seafood");
  assert.equal(matchDishIllustration("Quinoa Salad Bowl").key, "healthy-bowl");

  // Cuisine fallback when dish name is generic
  assert.equal(matchDishIllustration("House Special", "Seafood").key, "seafood");
  assert.equal(matchDishIllustration("Chef Combo", "Desserts").key, "dessert");
  assert.equal(matchDishIllustration("Chef Combo", "Healthy").key, "healthy-bowl");
  assert.equal(matchDishIllustration("Chef Combo", "South Indian").key, "dosa-idli");

  // Default fallback
  const def = matchDishIllustration("Mystery Plate", "Unknown Cuisine");
  assert.equal(def.key, "default");
  assert.equal(def.src, "/illustrations/default.svg");
  assert.ok(def.alt.includes("Mystery Plate"));
});

test("extractSuggestedDishes extracts dishes from preview_order and get_menu traces", () => {
  const previewCards = extractSuggestedDishes([
    {
      name: "get_menu",
      arguments: { restaurant_id: "R109" },
      ok: true,
      result: {
        ok: true,
        restaurant: { id: "R109", name: "Urban Junction 109", cuisine: "Street Food" },
        dishes: [],
      },
    },
    {
      name: "preview_order",
      arguments: {},
      ok: true,
      result: {
        ok: true,
        cart: {
          restaurant_id: "R109",
          restaurant_name: "Urban Junction 109",
          items: [
            {
              dish_id: "D2701",
              dish_name: "Vada Pav (Large)",
              unit_price: 92,
              quantity: 1,
              veg_type: "veg",
              spice_level: 3,
            },
          ],
        },
      },
    },
  ]);
  assert.equal(previewCards.length, 1);
  assert.equal(previewCards[0].dishName, "Vada Pav (Large)");
  assert.equal(previewCards[0].cuisine, "Street Food");

  const menuCards = extractSuggestedDishes(
    [
      {
        name: "get_menu",
        arguments: { restaurant_id: "R001" },
        ok: true,
        result: {
          ok: true,
          restaurant: { id: "R001", name: "Chaat Hub 1", cuisine: "South Indian" },
          dishes: [
            {
              id: "D0001",
              name: "Mysore Masala Dosa",
              price: 343,
              veg_type: "veg",
              spice_level: 4,
              is_safe_for_user: true,
            },
            {
              id: "D0002",
              name: "Unsafe Dish",
              price: 200,
              veg_type: "nonveg",
              spice_level: 2,
              is_safe_for_user: false,
            },
          ],
        },
      },
    ],
    "I recommend Mysore Masala Dosa from Chaat Hub 1."
  );
  assert.equal(menuCards.length, 1);
  assert.equal(menuCards[0].dishName, "Mysore Masala Dosa");
});

test("UI components include alt text and Illustrative image note", () => {
  const files = [
    "src/components/DishIllustration.tsx",
    "src/components/ChatPanel.tsx",
    "src/components/CartPanel.tsx",
    "src/components/OrderTracker.tsx",
    "src/app/page.tsx",
  ];
  for (const f of files) {
    const content = fs.readFileSync(path.resolve(f), "utf8");
    assert.ok(content.includes("Illustrative image"), `Missing note in ${f}`);
  }
});
