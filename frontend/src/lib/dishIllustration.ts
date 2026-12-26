import type { ToolTraceItem } from "./types";

export type DishIllustrationKey =
  | "biryani"
  | "dosa-idli"
  | "paneer-curry"
  | "noodles"
  | "dessert"
  | "seafood"
  | "street-food"
  | "healthy-bowl"
  | "default";

export interface DishIllustrationMeta {
  key: DishIllustrationKey;
  src: string;
  categoryLabel: string;
  alt: string;
}

const CATEGORY_LABELS: Record<DishIllustrationKey, string> = {
  biryani: "Biryani",
  "dosa-idli": "Dosa and idli",
  "paneer-curry": "Paneer and curry",
  noodles: "Noodles and Indo-Chinese",
  dessert: "Dessert",
  seafood: "Seafood",
  "street-food": "Street food",
  "healthy-bowl": "Healthy bowl",
  default: "Plated meal",
};

const DISH_NAME_RULES: { key: DishIllustrationKey; pattern: RegExp }[] = [
  // Check multi-word street food phrases before generic "vada" or "roll"
  {
    key: "street-food",
    pattern:
      /\b(vada pav|pani puri|bhel|chaat|samosa|pav bhaji|kachori|kathi roll|chole bhature|aloo tikki|sev puri|dahi puri)\b/i,
  },
  { key: "biryani", pattern: /\b(biryani|pulao|pulav|dum rice|tahari)\b/i },
  {
    key: "dosa-idli",
    pattern: /\b(dosa|idli|uttapam|medu vada|vada|upma|pongal|appam|sambar|pesarattu)\b/i,
  },
  {
    key: "dessert",
    pattern:
      /\b(gulab jamun|rasmalai|kheer|halwa|brownie|cake|custard|ice cream|kulfi|jalebi|payasam|ladoo|barfi|dessert|sweet|pastry|mousse|tiramisu|pudding|falooda|rasgulla)\b/i,
  },
  {
    key: "seafood",
    pattern:
      /\b(prawn|prawns|fish|crab|shrimp|seafood|pomfret|surmai|squid|lobster|salmon|mackerel|coastal)\b/i,
  },
  {
    key: "noodles",
    pattern:
      /\b(noodle|noodles|hakka|chowmein|fried rice|manchurian|momo|momos|dim sum|schezwan|spring roll|chilli paneer|chilli chicken|gobi manchurian|hot and sour|manchow)\b/i,
  },
  {
    key: "healthy-bowl",
    pattern:
      /\b(salad|bowl|quinoa|smoothie|oats|sprouts|avocado|healthy|millet|khichdi|protein|wrap|grilled)\b/i,
  },
  {
    key: "paneer-curry",
    pattern:
      /\b(paneer|curry|masala|makhani|korma|dal|tikka|kadai|palak|chole|rajma|kofta|rogan|butter chicken|kebab|naan|roti|paratha|thali|sabzi)\b/i,
  },
];

const CUISINE_MAP: Record<string, DishIllustrationKey> = {
  biryani: "biryani",
  "south indian": "dosa-idli",
  "north indian": "paneer-curry",
  chinese: "noodles",
  desserts: "dessert",
  dessert: "dessert",
  seafood: "seafood",
  "street food": "street-food",
  healthy: "healthy-bowl",
};

export function matchDishIllustration(
  dishName?: string | null,
  cuisine?: string | null
): DishIllustrationMeta {
  const cleanName = (dishName || "").trim();
  const cleanCuisine = (cuisine || "").trim().toLowerCase();

  let key: DishIllustrationKey = "default";

  // 1. Match dish name first
  if (cleanName) {
    for (const rule of DISH_NAME_RULES) {
      if (rule.pattern.test(cleanName)) {
        key = rule.key;
        break;
      }
    }
  }

  // 2. Fall back to restaurant cuisine
  if (key === "default" && cleanCuisine) {
    if (cleanCuisine in CUISINE_MAP) {
      key = CUISINE_MAP[cleanCuisine];
    } else {
      for (const [k, mapped] of Object.entries(CUISINE_MAP)) {
        if (cleanCuisine.includes(k)) {
          key = mapped;
          break;
        }
      }
    }
  }

  const categoryLabel = CATEGORY_LABELS[key];
  const alt = cleanName
    ? `${cleanName} — illustrative ${categoryLabel.toLowerCase()} icon`
    : `Illustrative ${categoryLabel.toLowerCase()} icon`;

  return {
    key,
    src: `/illustrations/${key}.svg`,
    categoryLabel,
    alt,
  };
}

export interface SuggestedDishCard {
  dishId: string;
  dishName: string;
  price: number;
  vegType?: string;
  spiceLevel?: number;
  restaurantName?: string;
  cuisine?: string;
  quantity?: number;
}

/**
 * Extract menu suggestions or previewed dishes from an assistant message's MCP tool trace
 * without changing any backend API or MCP tool schema.
 */
export function extractSuggestedDishes(
  toolCalls?: ToolTraceItem[],
  assistantText?: string
): SuggestedDishCard[] {
  if (!toolCalls || toolCalls.length === 0) return [];

  // Map restaurant_id -> { name, cuisine } from search_restaurants / get_menu calls
  const restMeta = new Map<string, { name: string; cuisine: string }>();
  for (const tc of toolCalls) {
    if (tc.ok === false || !tc.result) continue;
    if (tc.name === "search_restaurants" && Array.isArray(tc.result.restaurants)) {
      for (const r of tc.result.restaurants as Record<string, unknown>[]) {
        if (typeof r.id === "string") {
          restMeta.set(r.id, {
            name: typeof r.name === "string" ? r.name : r.id,
            cuisine: typeof r.cuisine === "string" ? r.cuisine : "",
          });
        }
      }
    } else if (tc.name === "get_menu" && tc.result.restaurant) {
      const r = tc.result.restaurant as Record<string, unknown>;
      if (typeof r.id === "string") {
        restMeta.set(r.id, {
          name: typeof r.name === "string" ? r.name : r.id,
          cuisine: typeof r.cuisine === "string" ? r.cuisine : "",
        });
      }
    }
  }

  // 1. Prefer preview_order / add_to_cart items if the turn previewed or added dishes
  for (let i = toolCalls.length - 1; i >= 0; i--) {
    const tc = toolCalls[i];
    if (
      tc.ok !== false &&
      (tc.name === "preview_order" || tc.name === "add_to_cart") &&
      tc.result?.cart
    ) {
      const cart = tc.result.cart as Record<string, unknown>;
      const items = Array.isArray(cart.items)
        ? (cart.items as Record<string, unknown>[])
        : [];
      if (items.length > 0) {
        const rid = typeof cart.restaurant_id === "string" ? cart.restaurant_id : "";
        const meta = restMeta.get(rid);
        const rName =
          typeof cart.restaurant_name === "string"
            ? cart.restaurant_name
            : meta?.name;
        return items.slice(0, 4).map((it) => ({
          dishId: String(it.dish_id || ""),
          dishName: String(it.dish_name || ""),
          price: Number(it.unit_price || 0),
          vegType: typeof it.veg_type === "string" ? it.veg_type : undefined,
          spiceLevel:
            typeof it.spice_level === "number" ? it.spice_level : undefined,
          restaurantName: rName,
          cuisine: meta?.cuisine,
          quantity: typeof it.quantity === "number" ? it.quantity : undefined,
        }));
      }
    }
  }

  // 2. Otherwise surface safe menu suggestions from get_menu (prioritizing dishes mentioned in text)
  const menuDishes: SuggestedDishCard[] = [];
  const seen = new Set<string>();
  const lowerReply = (assistantText || "").toLowerCase();

  for (const tc of toolCalls) {
    if (tc.ok === false || tc.name !== "get_menu" || !tc.result) continue;
    const rest = tc.result.restaurant as Record<string, unknown> | undefined;
    const rName = typeof rest?.name === "string" ? rest.name : undefined;
    const cuisine = typeof rest?.cuisine === "string" ? rest.cuisine : undefined;
    const dishes = Array.isArray(tc.result.dishes)
      ? (tc.result.dishes as Record<string, unknown>[])
      : [];

    for (const d of dishes) {
      if (d.is_safe_for_user === false) continue;
      const did = String(d.id || "");
      const dName = String(d.name || "");
      if (!did || !dName || seen.has(dName.toLowerCase())) continue;
      seen.add(dName.toLowerCase());
      menuDishes.push({
        dishId: did,
        dishName: dName,
        price: Number(d.price || 0),
        vegType: typeof d.veg_type === "string" ? d.veg_type : undefined,
        spiceLevel:
          typeof d.spice_level === "number" ? d.spice_level : undefined,
        restaurantName: rName,
        cuisine,
      });
    }
  }

  if (menuDishes.length === 0) return [];

  const mentioned = lowerReply
    ? menuDishes.filter((d) => lowerReply.includes(d.dishName.toLowerCase()))
    : [];
  if (mentioned.length > 0) {
    return mentioned.slice(0, 4);
  }
  return menuDishes.slice(0, 3);
}
