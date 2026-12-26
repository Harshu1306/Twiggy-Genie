import type { ServerSuggestedDish, ToolTraceItem } from "./types";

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
  etaMinutes?: number;
  vegType?: string;
  jainFriendly?: boolean;
  spiceLevel?: number;
  restaurantId?: string;
  restaurantName?: string;
  cuisine?: string;
  quantity?: number;
  isAlternative?: boolean;
}

function baseDishName(name: string): string {
  return name.replace(/\s*\([^)]*\)\s*$/, "").trim().toLowerCase();
}

const REQUESTED_DISH_TERMS = [
  "prawn curry",
  "egg fried rice",
  "fried rice",
  "hakka noodles",
  "masala dosa",
  "paneer biryani",
  "chicken biryani",
  "mutton biryani",
  "egg biryani",
  "biryani",
  "dosa",
  "idli",
  "upma",
  "thali",
  "khichdi",
  "dal makhani",
  "kadai paneer",
  "chilli paneer",
  "chole bhature",
  "paratha",
  "manchurian",
  "noodles",
  "gulab jamun",
  "rasmalai",
  "brownie",
  "custard",
  "chikki",
  "vada pav",
  "pav bhaji",
  "dabeli",
  "bhel puri",
  "pani puri",
  "kathi roll",
  "fish fry",
  "crab masala",
  "salad",
  "paneer",
  "curry",
];

const SNACK_PROMPT_RE =
  /\b(?:snack|snacks|snacking|nashta|nasta|chaat|street food|dabeli|vada pav|pav bhaji|bhel|pani puri|sev puri|dahi puri|samosa|kachori|pakora|pakoda|bhajji|medu vada|kathi roll|quick bite|evening bite|tea[- ]time)\b/i;

const SNACK_DISH_RE =
  /\b(?:dabeli|vada pav|bhel|pani puri|sev puri|dahi puri|chaat|samosa|kachori|pakora|pakoda|bhajji|medu vada|kathi roll|spring roll|momo|fries|tikki|cutlet|pav bhaji|sandwich|puff|nachos)\b/i;

const MAIN_MEAL_DISH_RE =
  /\b(?:biryani|thali|rice|pulao|pulav|khichdi|dosa|idli|upma|uttapam|pongal|noodles|curry|masala|dal|chole|bhature|paratha|roti|naan|kulcha|meals?|bowl|chettinad|paneer|korma|manchurian|chicken|mutton|fish|crab|prawn|salad)\b/i;

function isSnackDishCard(card: SuggestedDishCard): boolean {
  const name = card.dishName.toLowerCase();
  const cuisine = (card.cuisine || "").trim().toLowerCase();
  if (SNACK_DISH_RE.test(name)) return true;
  if (MAIN_MEAL_DISH_RE.test(name)) return false;
  return cuisine === "street food" || cuisine === "snacks" || cuisine === "chaat";
}

function detectRequestedDishTerm(userPrompt?: string): string | null {
  const low = (userPrompt || "").trim().toLowerCase();
  if (!low) return null;
  for (const term of REQUESTED_DISH_TERMS) {
    const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (new RegExp(`\\b${escaped}s?\\b`, "i").test(low)) {
      return term;
    }
  }
  return null;
}

/**
 * Build dish suggestion cards directly from MCP tool results (by dish_id), not by
 * fragile text parsing, so every phrasing and diet (including Jain) renders cards.
 */
export function extractSuggestedDishes(
  toolCalls?: ToolTraceItem[],
  assistantText?: string,
  userPrompt?: string,
  serverSuggestedDishes?: ServerSuggestedDish[]
): SuggestedDishCard[] {
  // 0. Prefer structured suggested_dishes built by the backend directly from tool results (by dish_id)
  if (serverSuggestedDishes && serverSuggestedDishes.length > 0) {
    return serverSuggestedDishes.slice(0, 4).map((d) => ({
      dishId: String(d.dish_id || ""),
      dishName: String(d.name || ""),
      price: Number(d.price || 0),
      etaMinutes:
        typeof d.estimated_eta_minutes === "number"
          ? d.estimated_eta_minutes
          : undefined,
      vegType: typeof d.veg_type === "string" ? d.veg_type : undefined,
      jainFriendly: d.jain_friendly === true,
      spiceLevel: typeof d.spice_level === "number" ? d.spice_level : undefined,
      restaurantId:
        typeof d.restaurant_id === "string" ? d.restaurant_id : undefined,
      restaurantName:
        typeof d.restaurant_name === "string" ? d.restaurant_name : undefined,
      cuisine: typeof d.cuisine === "string" ? d.cuisine : undefined,
      isAlternative: d.is_alternative ? true : undefined,
    }));
  }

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
          etaMinutes:
            typeof it.estimated_eta_minutes === "number"
              ? it.estimated_eta_minutes
              : typeof cart.estimated_eta_minutes === "number"
              ? cart.estimated_eta_minutes
              : undefined,
          vegType: typeof it.veg_type === "string" ? it.veg_type : undefined,
          jainFriendly: it.jain_friendly === true,
          spiceLevel:
            typeof it.spice_level === "number" ? it.spice_level : undefined,
          restaurantId: rid || undefined,
          restaurantName: rName,
          cuisine: meta?.cuisine,
          quantity: typeof it.quantity === "number" ? it.quantity : undefined,
        }));
      }
    }
  }

  // 2. Collect safe dishes by dish_id from get_menu AND search_restaurants matching_dishes
  const candidateDishes: SuggestedDishCard[] = [];
  const seenIds = new Set<string>();
  const lowerReply = (assistantText || "").toLowerCase();

  const pushCard = (card: SuggestedDishCard) => {
    if (!card.dishId || !card.dishName || seenIds.has(card.dishId)) return;
    seenIds.add(card.dishId);
    candidateDishes.push(card);
  };

  for (const tc of toolCalls) {
    if (tc.ok === false || !tc.result) continue;
    if (tc.name === "get_menu") {
      const rest = tc.result.restaurant as Record<string, unknown> | undefined;
      if (rest?.is_open === false) continue;
      const rId = typeof rest?.id === "string" ? rest.id : undefined;
      const rName = typeof rest?.name === "string" ? rest.name : undefined;
      const cuisine = typeof rest?.cuisine === "string" ? rest.cuisine : undefined;
      const dishes = Array.isArray(tc.result.dishes)
        ? (tc.result.dishes as Record<string, unknown>[])
        : [];
      for (const d of dishes) {
        if (d.is_safe_for_user === false) continue;
        pushCard({
          dishId: String(d.id || ""),
          dishName: String(d.name || ""),
          price: Number(d.price || 0),
          etaMinutes:
            typeof d.estimated_eta_minutes === "number"
              ? d.estimated_eta_minutes
              : undefined,
          vegType: typeof d.veg_type === "string" ? d.veg_type : undefined,
          jainFriendly: d.jain_friendly === true,
          spiceLevel:
            typeof d.spice_level === "number" ? d.spice_level : undefined,
          restaurantId: rId,
          restaurantName: rName,
          cuisine,
        });
      }
    } else if (
      tc.name === "search_restaurants" &&
      Array.isArray(tc.result.restaurants)
    ) {
      for (const r of tc.result.restaurants as Record<string, unknown>[]) {
        if (r.is_open === false) continue;
        const rId = typeof r.id === "string" ? r.id : undefined;
        const rName = typeof r.name === "string" ? r.name : undefined;
        const cuisine = typeof r.cuisine === "string" ? r.cuisine : undefined;
        const matched = Array.isArray(r.matching_dishes)
          ? (r.matching_dishes as Record<string, unknown>[])
          : [];
        for (const d of matched) {
          pushCard({
            dishId: String(d.dish_id || d.id || ""),
            dishName: String(d.name || ""),
            price: Number(d.price || 0),
            etaMinutes:
              typeof d.estimated_eta_minutes === "number"
                ? d.estimated_eta_minutes
                : undefined,
            vegType: typeof d.veg_type === "string" ? d.veg_type : undefined,
            jainFriendly: d.jain_friendly === true,
            spiceLevel:
              typeof d.spice_level === "number" ? d.spice_level : undefined,
            restaurantId: rId,
            restaurantName: rName,
            cuisine,
          });
        }
      }
    }
  }

  if (candidateDishes.length === 0) return [];
  if (!lowerReply.trim()) return [];

  const mentionsDish = (card: SuggestedDishCard) => {
    const full = card.dishName.toLowerCase();
    const base = baseDishName(card.dishName);
    return (
      lowerReply.includes(full) || (base.length >= 3 && lowerReply.includes(base))
    );
  };

  // If the user explicitly named a dish (e.g. "biryani"), show cards ONLY for matching dishes,
  // or for clearly labelled "Alternatives".
  const requestedTerm = detectRequestedDishTerm(userPrompt);
  if (requestedTerm) {
    const exactMatches = candidateDishes.filter((d) =>
      d.dishName.toLowerCase().includes(requestedTerm)
    );
    if (exactMatches.length > 0) {
      const mentioned = exactMatches.filter(mentionsDish);
      return (mentioned.length > 0 ? mentioned : exactMatches).slice(0, 3);
    }
    if (!/\balternatives?\b/i.test(lowerReply)) {
      return [];
    }
    const mentionedAlts = candidateDishes.filter(mentionsDish);
    const chosenAlts =
      mentionedAlts.length > 0 ? mentionedAlts : candidateDishes;
    return chosenAlts.slice(0, 3).map((d) => ({ ...d, isAlternative: true }));
  }

  // If the user asked for snacks, show ONLY snack-classified dishes (never thali/biryani/rice/curry),
  // or clearly labelled "Alternatives" if no safe snack exists.
  if (userPrompt && SNACK_PROMPT_RE.test(userPrompt)) {
    const snackMatches = candidateDishes.filter(isSnackDishCard);
    if (snackMatches.length > 0) {
      const mentionedSnacks = snackMatches.filter(mentionsDish);
      return (mentionedSnacks.length > 0 ? mentionedSnacks : snackMatches).slice(0, 3);
    }
    if (!/\balternatives?\b/i.test(lowerReply)) {
      return [];
    }
    const mentionedAlts = candidateDishes.filter(mentionsDish);
    const chosenAlts =
      mentionedAlts.length > 0 ? mentionedAlts : candidateDishes;
    return chosenAlts.slice(0, 3).map((d) => ({ ...d, isAlternative: true }));
  }

  // General request (e.g. Jain lunch, spicy under ₹300): build cards from tool results (by dish_id)
  // even when reply text abbreviates or paraphrases dish names.
  const mentioned = candidateDishes.filter(mentionsDish);
  if (mentioned.length > 0) {
    return mentioned.slice(0, 3);
  }
  if (
    /\b(?:no safe|couldn't find|not available|none matched)\b/i.test(lowerReply) &&
    !/\balternatives?\b/i.test(lowerReply)
  ) {
    return [];
  }
  return candidateDishes.slice(0, 3);
}

export function looksLikeModelDishList(content: string): boolean {
  const raw = (content || "").trim();
  if (!raw) return false;
  const low = raw.toLowerCase();
  if (/^\s*1\.\s+.+\n\s*2\.\s+/m.test(raw)) return true;
  let signals = 0;
  if (/₹\s*\d|\b(?:rs\.?|inr)\s*\d/i.test(low)) signals += 1;
  if (/\bspice\s*\d|\b\d+(?:\.\d+)?\s*\/\s*5\b/i.test(low)) signals += 1;
  if (/~\s*\d+\s*min|\b\d+\s*(?:min|mins|minutes?)\s*(?:eta|delivery)?\b/i.test(low)) {
    signals += 1;
  }
  if (/^\s*(?:\d+[.)]|[-*•])\s+\S+/m.test(raw)) signals += 1;
  return signals >= 2;
}

export interface SuggestionMessageLayout {
  hideBodyText: boolean;
  heading: string | null;
  followUp: string | null;
}

function stripSimpleMarkdown(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^\s*#+\s*/, "")
    .trim();
}

/**
 * When draggable dish suggestion cards are displayed (non-preview turns), suppress the
 * duplicated plain numbered list and show one short heading, the cards, and the closing question.
 */
export function splitSuggestionMessageLayout(
  content: string,
  cards: SuggestedDishCard[],
  isCartPreviewTurn: boolean
): SuggestionMessageLayout {
  if (cards.length === 0 || isCartPreviewTurn || !content.trim()) {
    return { hideBodyText: false, heading: null, followUp: null };
  }

  const lines = content
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l.length > 0);

  const isListLine = (line: string) =>
    /^(?:\d+[.)]|[-*•])\s+/.test(line) || /^\|.*\|$/.test(line);

  const firstListIdx = lines.findIndex(isListLine);
  let lastListIdx = -1;
  for (let i = lines.length - 1; i >= 0; i--) {
    if (isListLine(lines[i])) {
      lastListIdx = i;
      break;
    }
  }

  const defaultHeading = cards.every((c) => c.isAlternative)
    ? "Alternatives"
    : "Here are safe options matching your request";

  let heading = defaultHeading;
  let followUp = "Which one would you like?";

  if (firstListIdx >= 0) {
    const before = lines
      .slice(0, firstListIdx)
      .map(stripSimpleMarkdown)
      .filter((l) => l.length > 0);
    if (before.length > 0) {
      heading = before.join(" ").replace(/:+\s*$/, "");
    }

    const after = lines
      .slice(lastListIdx + 1)
      .map(stripSimpleMarkdown)
      .filter((l) => l.length > 0);
    if (after.length > 0) {
      followUp = after.join(" ");
    }
  } else {
    const nonQuestion = lines.filter((l) => !l.endsWith("?"));
    const questions = lines.filter((l) => l.endsWith("?"));
    if (nonQuestion.length > 0) {
      heading = stripSimpleMarkdown(nonQuestion[0]).replace(/:+\s*$/, "");
    }
    if (questions.length > 0) {
      followUp = stripSimpleMarkdown(questions[questions.length - 1]);
    }
  }

  return {
    hideBodyText: true,
    heading,
    followUp,
  };
}
