export const DATASET_ALLERGENS = [
  "peanut",
  "tree_nut",
  "dairy",
  "egg",
  "gluten",
  "shellfish",
  "soy",
] as const;

export const CITY_CENTROIDS: Record<string, [number, number]> = {
  Bengaluru: [12.96801, 77.5871],
  Chennai: [13.06893, 80.27467],
  Delhi: [28.62248, 77.21457],
  Hyderabad: [17.38923, 78.48036],
  Mumbai: [19.05897, 72.87822],
  Pune: [18.51159, 73.87447],
};

export const MAX_CITY_DISTANCE_KM = 50;

const ALLERGEN_ALIAS_MAP: Record<string, string> = {
  peanut: "peanut",
  peanuts: "peanut",
  groundnut: "peanut",
  groundnuts: "peanut",
  tree_nut: "tree_nut",
  tree_nuts: "tree_nut",
  "tree nut": "tree_nut",
  "tree nuts": "tree_nut",
  treenut: "tree_nut",
  treenuts: "tree_nut",
  nut: "tree_nut",
  nuts: "tree_nut",
  almond: "tree_nut",
  almonds: "tree_nut",
  cashew: "tree_nut",
  cashews: "tree_nut",
  walnut: "tree_nut",
  walnuts: "tree_nut",
  pistachio: "tree_nut",
  pistachios: "tree_nut",
  hazelnut: "tree_nut",
  hazelnuts: "tree_nut",
  dairy: "dairy",
  milk: "dairy",
  lactose: "dairy",
  cheese: "dairy",
  butter: "dairy",
  cream: "dairy",
  ghee: "dairy",
  curd: "dairy",
  yogurt: "dairy",
  egg: "egg",
  eggs: "egg",
  gluten: "gluten",
  wheat: "gluten",
  maida: "gluten",
  shellfish: "shellfish",
  prawn: "shellfish",
  prawns: "shellfish",
  shrimp: "shellfish",
  shrimps: "shellfish",
  crab: "shellfish",
  crabs: "shellfish",
  lobster: "shellfish",
  soy: "soy",
  soya: "soy",
  soybean: "soy",
  soybeans: "soy",
  tofu: "soy",
};

const DATASET_ALLERGEN_SET = new Set<string>(DATASET_ALLERGENS);

export function splitTerms(raw: string): string[] {
  return raw
    .replace(/[;\n]/g, ",")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export function mapAllergenTerm(raw: string): string | null {
  const cleaned = raw.trim().toLowerCase().replace(/-/g, "_");
  if (cleaned in ALLERGEN_ALIAS_MAP) {
    return ALLERGEN_ALIAS_MAP[cleaned];
  }
  const spaced = cleaned.replace(/_/g, " ");
  if (spaced in ALLERGEN_ALIAS_MAP) {
    return ALLERGEN_ALIAS_MAP[spaced];
  }
  return DATASET_ALLERGEN_SET.has(cleaned) ? cleaned : null;
}

export function parseAllergenInput(
  selectedChips: string[],
  rawText: string
): {
  matched: string[];
  mappedFromText: { input: string; mappedTo: string }[];
  unmatched: string[];
} {
  const matchedSet = new Set<string>();
  const mappedFromText: { input: string; mappedTo: string }[] = [];
  const unmatched: string[] = [];
  const seenUnmatched = new Set<string>();

  for (const chip of selectedChips) {
    const trimmed = chip.trim();
    if (!trimmed) continue;
    const mapped = mapAllergenTerm(trimmed);
    if (mapped) {
      matchedSet.add(mapped);
    } else {
      const key = trimmed.toLowerCase();
      if (!seenUnmatched.has(key)) {
        seenUnmatched.add(key);
        unmatched.push(trimmed);
      }
    }
  }

  for (const term of splitTerms(rawText)) {
    const mapped = mapAllergenTerm(term);
    if (mapped) {
      matchedSet.add(mapped);
      mappedFromText.push({ input: term, mappedTo: mapped });
    } else {
      const key = term.toLowerCase();
      if (!seenUnmatched.has(key)) {
        seenUnmatched.add(key);
        unmatched.push(term);
      }
    }
  }

  return {
    matched: Array.from(matchedSet).sort(),
    mappedFromText,
    unmatched,
  };
}

export function parseDislikedFoods(rawText: string): string[] {
  const seen = new Set<string>();
  for (const term of splitTerms(rawText)) {
    seen.add(term.toLowerCase());
  }
  return Array.from(seen).sort();
}

export function haversineKm(
  lat1: number,
  lng1: number,
  lat2: number,
  lng2: number
): number {
  const R = 6371;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

export function resolveClientLocationForCity(
  city: string,
  lat: number | null,
  lng: number | null
): { lat: number; lng: number; fellBack: boolean; note: string | null } {
  const [defLat, defLng] = CITY_CENTROIDS[city] || CITY_CENTROIDS.Bengaluru;
  if (lat === null || lng === null) {
    return {
      lat: defLat,
      lng: defLng,
      fellBack: true,
      note: `Using ${city}'s default location.`,
    };
  }
  const dist = haversineKm(lat, lng, defLat, defLng);
  if (dist > MAX_CITY_DISTANCE_KM) {
    return {
      lat: defLat,
      lng: defLng,
      fellBack: true,
      note: `Your current location is far from ${city}, so we're using ${city}'s default location.`,
    };
  }
  return {
    lat,
    lng,
    fellBack: false,
    note: `Using your current location in ${city}.`,
  };
}
