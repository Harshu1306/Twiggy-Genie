import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  extractSuggestedDishes,
  looksLikeModelDishList,
  matchDishIllustration,
  splitSuggestionMessageLayout,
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

  // Named dish request ("need a veg biryani under 500"):
  // 1) Never falls back to first 3 menu dishes when assistantText is blank
  const menuTrace = [
    {
      name: "get_menu",
      arguments: { restaurant_id: "R950" },
      ok: true,
      result: {
        ok: true,
        restaurant: { id: "R950", name: "Biryani Hub Supreme", cuisine: "Healthy" },
        dishes: [
          {
            id: "D9501",
            name: "Sprouts Chaat",
            price: 270,
            veg_type: "veg",
            spice_level: 2,
            is_safe_for_user: true,
          },
          {
            id: "D9502",
            name: "Quinoa Salad",
            price: 338,
            veg_type: "veg",
            spice_level: 0,
            is_safe_for_user: true,
          },
        ],
      },
    },
  ];
  assert.equal(extractSuggestedDishes(menuTrace, "", "need a veg biryani under 500").length, 0);

  // 2) Never dumps unrelated salads/chaat when reply does not explicitly label Alternatives
  const noWrongCards = extractSuggestedDishes(
    menuTrace,
    "No veg biryani was found at Biryani Hub Supreme.",
    "need a veg biryani under 500"
  );
  assert.equal(noWrongCards.length, 0);

  // 3) Shows clearly labelled Alternatives cards ONLY when reply explicitly labels "Alternatives"
  const alternativeCards = extractSuggestedDishes(
    menuTrace,
    "No safe veg biryani was found under ₹500.\n\nAlternatives:\n1. Quinoa Salad — Biryani Hub Supreme, ₹338",
    "need a veg biryani under 500"
  );
  assert.equal(alternativeCards.length, 1);
  assert.equal(alternativeCards[0].dishName, "Quinoa Salad");
  assert.equal(alternativeCards[0].isAlternative, true);

  // 4) Extracts matching_dishes from search_restaurants and shows ONLY biryani cards
  const biryaniCards = extractSuggestedDishes(
    [
      {
        name: "search_restaurants",
        arguments: { query: "veg biryani" },
        ok: true,
        result: {
          ok: true,
          restaurants: [
            {
              id: "R902",
              name: "Nizam Biryani Second",
              cuisine: "Biryani",
              is_open: true,
              matching_dishes: [
                {
                  dish_id: "D9021",
                  name: "Veg Dum Biryani",
                  price: 290,
                  estimated_eta_minutes: 22,
                  spice_level: 3,
                  veg_type: "veg",
                },
              ],
            },
          ],
        },
      },
    ],
    "1. Veg Dum Biryani — Nizam Biryani Second, ₹290, ~22 min ETA, spice 3/5\nWhich one would you like?",
    "need a veg biryani under 500"
  );
  assert.equal(biryaniCards.length, 1);
  assert.equal(biryaniCards[0].dishName, "Veg Dum Biryani");
  assert.equal(biryaniCards[0].isAlternative, undefined);
});

test("Jain lunch builds draggable cards from tool results (by dish_id) without repeating list text", () => {
  const jainMenuTrace = [
    {
      name: "get_menu",
      arguments: { restaurant_id: "R801", safe_only: true },
      ok: true,
      result: {
        ok: true,
        restaurant: {
          id: "R801",
          name: "Sattvic Bowl Kitchen",
          cuisine: "Healthy",
          is_open: true,
        },
        dishes: [
          {
            id: "D8011",
            name: "Millet Khichdi (Regular)",
            price: 190,
            estimated_eta_minutes: 22,
            veg_type: "veg",
            jain_friendly: true,
            spice_level: 1,
            is_safe_for_user: true,
          },
          {
            id: "D8012",
            name: "Idli Sambar (Combo)",
            price: 220,
            estimated_eta_minutes: 25,
            veg_type: "veg",
            jain_friendly: true,
            spice_level: 1,
            is_safe_for_user: true,
          },
        ],
      },
    },
  ];

  // Even when Genie abbreviates or rephrases dish names in plain text, cards come from tool dish_id
  const replyText =
    "Safe Jain lunch options:\n1. Millet Khichdi — Sattvic Bowl Kitchen, ₹190\n2. Steamed south indian combo\nWhich one would you like?";
  const fromTrace = extractSuggestedDishes(
    jainMenuTrace,
    replyText,
    "Get me a light Jain lunch"
  );
  assert.ok(fromTrace.length >= 1);
  assert.equal(fromTrace[0].dishId, "D8011");
  assert.equal(fromTrace[0].dishName, "Millet Khichdi (Regular)");
  assert.equal(fromTrace[0].etaMinutes, 22);
  assert.equal(fromTrace[0].spiceLevel, 1);
  assert.equal(fromTrace[0].vegType, "veg");
  assert.equal(fromTrace[0].jainFriendly, true);
  assert.equal(fromTrace[0].restaurantId, "R801");

  // Server-provided structured suggested_dishes (by dish_id) ALWAYS builds all cards regardless of phrasing
  const fromServer = extractSuggestedDishes(
    jainMenuTrace,
    "Here are two light options for you.\nWhich one would you like?",
    "Get me a light Jain lunch",
    [
      {
        dish_id: "D8011",
        name: "Millet Khichdi (Regular)",
        restaurant_id: "R801",
        restaurant_name: "Sattvic Bowl Kitchen",
        cuisine: "Healthy",
        price: 190,
        estimated_eta_minutes: 22,
        spice_level: 1,
        veg_type: "veg",
        jain_friendly: true,
        is_alternative: false,
      },
      {
        dish_id: "D8012",
        name: "Idli Sambar (Combo)",
        restaurant_id: "R801",
        restaurant_name: "Sattvic Bowl Kitchen",
        cuisine: "Healthy",
        price: 220,
        estimated_eta_minutes: 25,
        spice_level: 1,
        veg_type: "veg",
        jain_friendly: true,
        is_alternative: false,
      },
    ]
  );
  assert.equal(fromServer.length, 2);
  assert.equal(fromServer[0].jainFriendly, true);
  assert.equal(fromServer[1].dishId, "D8012");
  assert.equal(fromServer[1].etaMinutes, 25);

  // Duplicated numbered list text is suppressed into one short heading + cards + follow-up question
  const layout = splitSuggestionMessageLayout(replyText, fromServer, false);
  assert.equal(layout.hideBodyText, true);
  assert.equal(layout.heading, "Safe Jain lunch options");
  assert.equal(layout.followUp, "Which one would you like?");

  // Cart preview turns keep their full preview text visible
  const previewLayout = splitSuggestionMessageLayout(
    "Cart preview: 1x Millet Khichdi — ₹190. Reply 'yes' to confirm.",
    fromServer,
    true
  );
  assert.equal(previewLayout.hideBodyText, false);

  // ChatPanel renders ETA, Jain label, and suppresses duplicated body text
  const chatSrc = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  assert.ok(chatSrc.includes("suggestionLayout.hideBodyText"));
  assert.ok(chatSrc.includes("~{dish.etaMinutes} min"));
  assert.ok(chatSrc.includes("dish.jainFriendly"));
  assert.ok(chatSrc.includes("Jain"));
});

test("never parses invented model dish lists into cards and detects ungrounded dish lists", () => {
  const inventedReply =
    "Here are 3 options:\n" +
    "1. Soy-based Paneer-Free Curry — Green Leaf Café 112, ₹240, ~25 min ETA, spice 2.2/5\n" +
    "2. Crispy Herb Bowl — Moss Kitchen 88, ₹260, ~22 min ETA, spice 1.5/5\n" +
    "Which one would you like?";
  assert.deepEqual(
    extractSuggestedDishes([], inventedReply, "Suggest a safe dinner"),
    []
  );
  assert.equal(looksLikeModelDishList(inventedReply), true);
  assert.equal(
    looksLikeModelDishList("What cuisine or budget are you in the mood for?"),
    false
  );
  const chatSrc = fs.readFileSync(
    path.resolve("src/components/ChatPanel.tsx"),
    "utf8"
  );
  assert.ok(chatSrc.includes("suppressUngroundedDishText"));
  assert.ok(chatSrc.includes("looksLikeModelDishList"));
});

test("snack prompt returns only snack cards or clearly labelled Alternatives", () => {
  const mixedTrace: ToolTraceItem[] = [
    {
      name: "search_restaurants",
      ok: true,
      result: {
        ok: true,
        restaurants: [
          {
            id: "R012",
            name: "Coastal Kitchen 12",
            cuisine: "Seafood",
            is_open: true,
            matching_dishes: [
              {
                dish_id: "D0301",
                name: "Veg Thali (Coastal)",
                price: 260,
                estimated_eta_minutes: 24,
                spice_level: 2,
                veg_type: "veg",
                jain_friendly: false,
              },
            ],
          },
          {
            id: "R008",
            name: "Dosa Cafe 8",
            cuisine: "Street Food",
            is_open: true,
            matching_dishes: [
              {
                dish_id: "D0181",
                name: "Vada Pav",
                price: 143,
                estimated_eta_minutes: 20,
                spice_level: 3,
                veg_type: "veg",
                jain_friendly: false,
              },
            ],
          },
        ],
      },
    },
  ];

  const snackCards = extractSuggestedDishes(
    mixedTrace,
    "Here are safe snack options:\n1. Vada Pav — Dosa Cafe 8, ₹143\nWhich one would you like?",
    "Suggest some safe evening snacks"
  );
  assert.equal(snackCards.length, 1);
  assert.equal(snackCards[0].dishId, "D0181");
  assert.equal(snackCards[0].dishName, "Vada Pav");

  // When only a thali exists and reply has no Alternatives heading -> 0 cards
  const mealOnlyTrace: ToolTraceItem[] = [
    {
      name: "search_restaurants",
      ok: true,
      result: {
        ok: true,
        restaurants: [
          (
            mixedTrace[0].result?.restaurants as Record<string, unknown>[]
          )[0],
        ],
      },
    },
  ];
  assert.deepEqual(
    extractSuggestedDishes(
      mealOnlyTrace,
      "1. Veg Thali (Coastal) — Coastal Kitchen 12, ₹260",
      "snacks"
    ),
    []
  );

  // When reply clearly states Alternatives: -> meal card tagged isAlternative=true
  const altCards = extractSuggestedDishes(
    mealOnlyTrace,
    "No safe snacks are available because of your allergies.\n\nAlternatives:\n1. Veg Thali (Coastal) — Coastal Kitchen 12, ₹260",
    "snacks"
  );
  assert.equal(altCards.length, 1);
  assert.equal(altCards[0].dishId, "D0301");
  assert.equal(altCards[0].isAlternative, true);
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
