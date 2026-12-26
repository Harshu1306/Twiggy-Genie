import type {
  ApiTokenInfo,
  CartSummary,
  ChatMessage,
  ChatSession,
  DietType,
  OrderPreviewResponse,
  OrderSummary,
  PlaceOrderResponse,
  ProfileUpdateResponse,
  ServerSuggestedDish,
  ToolTraceItem,
  UserProfile,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, "") ||
  "http://localhost:8000";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

export class ApiError extends Error {
  status: number;
  errorCode: string | null;
  extra: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    errorCode: string | null = null,
    extra: Record<string, unknown> = {}
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.extra = extra;
  }
}

function extractApiErrorMessage(data: unknown, status: number): {
  message: string;
  errorCode: string | null;
} {
  if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;
    const errorCode =
      typeof obj.error_code === "string" ? obj.error_code : null;
    if (typeof obj.message === "string" && obj.message.trim()) {
      return { message: obj.message, errorCode };
    }
    if (typeof obj.detail === "string" && obj.detail.trim()) {
      return { message: obj.detail, errorCode };
    }
    if (Array.isArray(obj.detail) && obj.detail.length > 0) {
      const first = obj.detail[0] as Record<string, unknown>;
      if (typeof first?.msg === "string") {
        return {
          message: first.msg.replace(/^Value error,\s*/i, ""),
          errorCode,
        };
      }
    }
  }
  return { message: `Request failed with status ${status}`, errorCode: null };
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  requireAuth = true
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (requireAuth) {
    const token = getStoredToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const { message, errorCode } = extractApiErrorMessage(data, res.status);
    const extra =
      data && typeof data === "object" ? (data as Record<string, unknown>) : {};
    throw new ApiError(message, res.status, errorCode, extra);
  }
  return data as T;
}

export async function signup(payload: {
  email: string;
  password: string;
  name: string;
  city: string;
  address?: string;
  diet: DietType;
  allergens: string[];
  default_budget?: number | null;
}): Promise<{ user: UserProfile; token: string }> {
  return apiFetch(
    "/api/auth/signup",
    { method: "POST", body: JSON.stringify(payload) },
    false
  );
}

export async function login(payload: {
  email: string;
  password: string;
}): Promise<{ user: UserProfile; token: string }> {
  return apiFetch(
    "/api/auth/login",
    { method: "POST", body: JSON.stringify(payload) },
    false
  );
}

export async function createDemoEvalToken(payload: {
  diet: DietType;
  allergens: string[];
  city: string;
  budget?: number | null;
}): Promise<{ token: string }> {
  const body: Record<string, unknown> = {
    diet: payload.diet,
    allergens: payload.allergens,
    city: payload.city,
  };
  if (payload.budget) body.budget = payload.budget;
  return apiFetch(
    "/api/eval/token",
    { method: "POST", body: JSON.stringify(body) },
    false
  );
}

export async function getProfile(): Promise<UserProfile> {
  return apiFetch("/api/profile");
}

export async function updateProfile(payload: {
  name?: string;
  address?: string;
  city?: string;
  lat?: number;
  lng?: number;
  diet?: DietType;
  allergens?: string[];
  allergen_text?: string;
  disliked_foods?: string[];
  disliked_foods_text?: string;
  default_budget?: number | null;
  clear_default_budget?: boolean;
  preferences_configured?: boolean;
}): Promise<ProfileUpdateResponse> {
  return apiFetch("/api/profile", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function listTokens(): Promise<ApiTokenInfo[]> {
  return apiFetch("/api/auth/tokens");
}

export async function createToken(label: string): Promise<{
  id: string;
  label: string;
  token: string;
  created_at: string;
}> {
  return apiFetch("/api/auth/tokens", {
    method: "POST",
    body: JSON.stringify({ label }),
  });
}

export async function revokeToken(tokenId: string): Promise<void> {
  return apiFetch(`/api/auth/tokens/${tokenId}`, { method: "DELETE" });
}

export async function getCart(): Promise<{ ok: boolean; cart: CartSummary }> {
  return apiFetch("/api/cart");
}

export async function addToCart(payload: {
  dish_id: string;
  quantity?: number;
  mode?: "add" | "set" | "remove";
  replace_cart?: boolean;
}): Promise<{ ok: boolean; cart: CartSummary }> {
  return apiFetch("/api/cart/items", {
    method: "POST",
    body: JSON.stringify({
      dish_id: payload.dish_id,
      quantity: payload.quantity ?? 1,
      mode: payload.mode ?? "add",
      replace_cart: payload.replace_cart ?? false,
    }),
  });
}

export async function updateCartItemQty(
  dishId: string,
  quantity: number
): Promise<{ ok: boolean; cart: CartSummary }> {
  return apiFetch(`/api/cart/items/${dishId}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export async function clearCart(): Promise<{ ok: boolean; cart: CartSummary }> {
  return apiFetch("/api/cart", { method: "DELETE" });
}

export async function previewOrder(payload?: {
  override_profile_budget?: boolean;
}): Promise<OrderPreviewResponse> {
  return apiFetch("/api/orders/preview", {
    method: "POST",
    body: JSON.stringify({
      override_profile_budget: payload?.override_profile_budget ?? false,
    }),
  });
}

export async function placeOrder(payload: {
  confirmation_id: string;
  override_profile_budget?: boolean;
}): Promise<PlaceOrderResponse> {
  const token = getStoredToken();
  const res = await fetch(`${API_BASE_URL}/api/orders`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      confirmation_id: payload.confirmation_id,
      override_profile_budget: payload.override_profile_budget ?? false,
    }),
  });
  const data = await res.json().catch(() => ({}));
  // High-value (> ₹2,000) step-1 returns HTTP 409 with second_confirmation_id
  if (
    res.status === 409 &&
    data &&
    typeof data === "object" &&
    (data as Record<string, unknown>).error_code ===
      "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED" &&
    typeof (data as Record<string, unknown>).second_confirmation_id === "string"
  ) {
    return data as PlaceOrderResponse;
  }
  if (!res.ok) {
    const { message, errorCode } = extractApiErrorMessage(data, res.status);
    const extra =
      data && typeof data === "object" ? (data as Record<string, unknown>) : {};
    throw new ApiError(message, res.status, errorCode, extra);
  }
  return data as PlaceOrderResponse;
}

export async function listOrders(): Promise<OrderSummary[]> {
  return apiFetch("/api/orders");
}

export async function cancelOrder(
  orderId: string
): Promise<{ ok: boolean; order: OrderSummary }> {
  return apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST" });
}

export async function createChatSession(title?: string): Promise<ChatSession> {
  return apiFetch("/api/chat/sessions", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export async function listChatSessions(): Promise<ChatSession[]> {
  return apiFetch("/api/chat/sessions");
}

export async function getChatSession(
  sessionId: string
): Promise<ChatSession & { messages: ChatMessage[] }> {
  return apiFetch(`/api/chat/sessions/${sessionId}`);
}

export interface StreamCallbacks {
  onUserMessage?: (payload: { id: string; content: string }) => void;
  onEditNotice?: (payload: {
    truncated_count: number;
    placed_order_ids: string[];
    notice: string | null;
  }) => void;
  onStatus?: (message: string) => void;
  onToolCall: (tc: { name: string; arguments: Record<string, unknown> }) => void;
  onToolResult: (tr: ToolTraceItem) => void;
  onCartUpdate: (cart: CartSummary) => void;
  onOrderUpdate: (order: OrderSummary) => void;
  onToken: (text: string) => void;
  onDone: (payload: {
    message_id: string;
    content: string;
    tool_calls: ToolTraceItem[];
    suggested_dishes?: ServerSuggestedDish[];
    pending_confirmation_step: number;
    pending_budget_override_needed: boolean;
    metrics: ChatMessage["metrics"];
  }) => void;
  onError: (msg: string, retryable?: boolean) => void;
}

function sanitizeClientErrorMessage(status: number, rawText: string): string {
  if (status === 429 || status >= 500) {
    return "The AI service is busy. Please try again shortly.";
  }
  const trimmed = (rawText || "").trim();
  if (
    !trimmed ||
    trimmed.length > 220 ||
    /https?:\/\//i.test(trimmed) ||
    trimmed.startsWith("<") ||
    trimmed.startsWith("{")
  ) {
    return "The AI service is temporarily unavailable. Please try again shortly.";
  }
  return trimmed;
}

const CHAT_STREAM_TIMEOUT_MS = 45_000;

async function consumeChatSSE(
  url: string,
  body: Record<string, unknown>,
  callbacks: StreamCallbacks
): Promise<void> {
  const token = getStoredToken();
  const controller = new AbortController();
  const timeoutId = globalThis.setTimeout(
    () => controller.abort(),
    CHAT_STREAM_TIMEOUT_MS
  );
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
  } catch {
    globalThis.clearTimeout(timeoutId);
    callbacks.onError("The AI service is busy. Please try again shortly.", true);
    return;
  }

  if (!res.ok || !res.body) {
    globalThis.clearTimeout(timeoutId);
    const errText = await res
      .text()
      .catch(() => "The AI service is busy. Please try again shortly.");
    callbacks.onError(sanitizeClientErrorMessage(res.status, errText), true);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "";
  let receivedTerminal = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const rawLine of lines) {
        const line = rawLine.trimEnd();
        if (line.startsWith("event: ")) {
          currentEvent = line.slice(7).trim();
        } else if (line.startsWith("data: ")) {
          const rawJson = line.slice(6);
          try {
            const parsed = JSON.parse(rawJson);
            if (currentEvent === "user_message")
              callbacks.onUserMessage?.(parsed);
            else if (currentEvent === "edit_notice")
              callbacks.onEditNotice?.(parsed);
            else if (currentEvent === "status" && parsed.message)
              callbacks.onStatus?.(String(parsed.message));
            else if (currentEvent === "tool_call") callbacks.onToolCall(parsed);
            else if (currentEvent === "tool_result")
              callbacks.onToolResult(parsed);
            else if (currentEvent === "cart_update" && parsed.cart)
              callbacks.onCartUpdate(parsed.cart);
            else if (currentEvent === "order_update" && parsed.order)
              callbacks.onOrderUpdate(parsed.order);
            else if (currentEvent === "token")
              callbacks.onToken(parsed.text || "");
            else if (currentEvent === "done") {
              receivedTerminal = true;
              callbacks.onDone(parsed);
            } else if (currentEvent === "error") {
              receivedTerminal = true;
              const rawMsg =
                typeof parsed.message === "string" ? parsed.message : "";
              const safeMsg =
                rawMsg && !/https?:\/\//i.test(rawMsg)
                  ? rawMsg
                  : "The AI service is busy. Please try again shortly.";
              callbacks.onError(safeMsg, parsed.retryable !== false);
            }
          } catch {
            // Ignore malformed partial JSON lines
          }
        }
      }
    }
    if (!receivedTerminal) {
      callbacks.onError(
        "The AI service is busy. Please try again shortly.",
        true
      );
    }
  } catch {
    if (!receivedTerminal) {
      callbacks.onError(
        "The AI service is busy. Please try again shortly.",
        true
      );
    }
  } finally {
    globalThis.clearTimeout(timeoutId);
  }
}

export async function sendChatMessageStream(
  sessionId: string,
  content: string,
  callbacks: StreamCallbacks,
  isRetry = false
): Promise<void> {
  return consumeChatSSE(
    `${API_BASE_URL}/api/chat/sessions/${sessionId}/messages`,
    { content, is_retry: isRetry },
    callbacks
  );
}

export async function editChatMessageStream(
  sessionId: string,
  messageId: string,
  content: string,
  callbacks: StreamCallbacks
): Promise<void> {
  return consumeChatSSE(
    `${API_BASE_URL}/api/chat/sessions/${sessionId}/messages/${messageId}/edit`,
    { content },
    callbacks
  );
}

export function subscribeOrderEvents(
  orderId: string,
  onOrder: (order: OrderSummary) => void,
  onDone?: () => void
): () => void {
  const controller = new AbortController();
  const token = getStoredToken();

  (async () => {
    let terminal = false;
    let attempts = 0;
    const maxAttempts = 20;

    while (!controller.signal.aborted && !terminal && attempts < maxAttempts) {
      attempts += 1;
      try {
        const res = await fetch(
          `${API_BASE_URL}/api/orders/${orderId}/events?poll_interval=1.0`,
          {
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            signal: controller.signal,
          }
        );
        if (!res.ok || !res.body) {
          if (res.status === 401 || res.status === 403 || res.status === 404) {
            break;
          }
        } else {
          attempts = 0;
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split("\n");
            buffer = lines.pop() ?? "";
            for (const rawLine of lines) {
              const line = rawLine.trimEnd();
              if (line.startsWith("data: ")) {
                try {
                  const order = JSON.parse(line.slice(6)) as OrderSummary;
                  onOrder(order);
                  if (
                    order.status === "DELIVERED" ||
                    order.status === "CANCELLED"
                  ) {
                    terminal = true;
                  }
                } catch {
                  // ignore malformed event chunks
                }
              }
            }
          }
        }
      } catch {
        if (controller.signal.aborted) break;
      }

      if (!terminal && !controller.signal.aborted) {
        await new Promise((resolve) => globalThis.setTimeout(resolve, 1500));
      }
    }

    if (!controller.signal.aborted) {
      onDone?.();
    }
  })();

  return () => controller.abort();
}
