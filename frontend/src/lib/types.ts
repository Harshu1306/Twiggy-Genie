export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export const CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
] as const;

export const KNOWN_ALLERGENS = [
  "peanut",
  "tree_nut",
  "dairy",
  "egg",
  "gluten",
  "shellfish",
  "soy",
] as const;

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  address: string;
  city: string;
  lat: number;
  lng: number;
  diet: DietType;
  allergens: string[];
  disliked_foods: string[];
  default_budget: number | null;
  preferences_configured: boolean;
  profile_version: number;
  created_at: string;
}

export interface ProfileUpdateResponse extends UserProfile {
  unmatched_allergens: string[];
  warnings: string[];
  removed_cart_items: string[];
  location_fallback_used: boolean;
  cart: CartSummary | null;
}

export interface ApiTokenInfo {
  id: string;
  label: string;
  expires_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  prep_minutes: number;
  estimated_eta_minutes: number;
}

export interface CartSummary {
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  items: CartItem[];
  subtotal_rupees: number;
  delivery_fee_rupees: number;
  tax_rupees: number;
  total_rupees: number;
  estimated_eta_minutes: number | null;
  effective_diet: DietType;
  effective_allergens: string[];
  effective_max_budget: number | null;
  cart_version: number;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface OrderTimelineStep {
  status: OrderStatus;
  timestamp: string;
  completed: boolean;
}

export interface OrderSummary {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  status: OrderStatus;
  can_cancel: boolean;
  items: {
    dish_id: string;
    dish_name: string;
    unit_price: number;
    quantity: number;
    line_total: number;
  }[];
  subtotal_rupees: number;
  delivery_fee_rupees: number;
  tax_rupees: number;
  total_rupees: number;
  eta_minutes: number;
  delivery_address: string;
  placed_at: string;
  cancelled_at: string | null;
  timeline: OrderTimelineStep[];
}

export interface ToolTraceItem {
  name: string;
  arguments: Record<string, unknown>;
  ok?: boolean;
  error_code?: string | null;
  result?: Record<string, unknown>;
  pending?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_calls?: ToolTraceItem[];
  order?: OrderSummary | null;
  error?: boolean;
  retryable?: boolean;
  retryPrompt?: string;
  metrics?: {
    tool_call_count: number;
    latency_ms: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
  };
}

export interface ChatSession {
  id: string;
  title: string | null;
  pending_confirmation_id: string | null;
  pending_confirmation_step: number;
  pending_budget_override_needed: boolean;
  created_at: string;
  updated_at: string;
}
