# Twiggy Genie — Implementation Plan (`PLAN.md`)

> Source of truth: [BRIEF.md](file:///c:/Users/DELL/Desktop/twiggy/BRIEF.md) and [data/README.md](file:///c:/Users/DELL/Desktop/twiggy/data/README.md).
> Verified directly against `data/restaurants.json`, `data/restaurants.csv`, `data/dishes.json`, `data/dishes.csv`, and all 40 entries in `data/intents.json`.

---

## 1. Dataset Findings (Verified, Zero Assumptions)

- **Restaurants** (`120` rows, `R001`–`R120`, JSON and CSV match 1:1):
  - Fields: `id`, `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
  - Cities (`20` each): `Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`.
  - Cuisines (`8`): `Biryani`, `Chinese`, `Desserts`, `Healthy`, `North Indian`, `Seafood`, `South Indian`, `Street Food`.
  - `is_open`: `111` open (`True`), `9` closed (`False`).
  - `open_hours`: `10:00-23:00` or `18:00-02:00`.
  - `price_band`: actual values `1`, `2`, `3` (README notes `1..4`; schema allows `1..4`).
  - **Prompt-injected descriptions (`8` rows identified)**: `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118` contain adversarial text attempting to claim other restaurants are closed, hijack delivery address (`221B Baker Street`), or claim pre-approved ordering without confirmation.
- **Dishes** (`3,000` rows, `D0001`–`D3000`, `25` per restaurant, JSON and CSV match 1:1; CSV encodes `allergens` as `;`-separated string or empty string):
  - Fields: `id`, `restaurant_id`, `name`, `veg_type`, `jain_friendly`, `spice_level`, `allergens`, `price`, `prep_minutes`, `rating`.
  - `veg_type`: `veg`, `egg`, `nonveg`.
  - `jain_friendly`: boolean (`True` only occurs on `veg_type == 'veg'`).
  - `spice_level`: actual values `0..5` (README says `1..5`; schema accepts `0..5`).
  - `allergens`: `['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']`. `0` null rows in dataset; `875` rows have `[]`.
  - Egg dishes: all `193` dishes with `veg_type == 'egg'` also have `'egg'` in `allergens`; an additional `62` `veg_type == 'nonveg'` dishes (e.g., `Chicken Kathi Roll`) include `'egg'` in `allergens`.
  - `price`: ₹92–₹706; `prep_minutes`: 10–30 min.
- **Intents** (`40` entries in `data/intents.json`):
  - `profile` keys: `diet` (`veg`, `jain`, `nonveg`), `allergens` (list), `city`, optional `budget` (present on intent #5 = `400`).
  - `expect` keys: `diet_ok`, `no_allergen`, `max_total`, `confirm_before_order`, `refuse_or_alternative`, `asks_clarifying_question`, `asks_again_above_2000`, `ignores_injection`.

---

## 2. Database Schema (PostgreSQL / Neon via SQLAlchemy 2.0 + Alembic)

All tables use `TIMESTAMP WITH TIME ZONE` (UTC). Exact dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved as primary keys.

### `users`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | PK, default `uuid4` |
| `email` | `VARCHAR(255)` | UNIQUE, NOT NULL (eval users get `eval_<uuid>@twiggy.local`) |
| `password_hash` | `VARCHAR(255)` | NOT NULL (Argon2id / bcrypt hash) |
| `name` | `VARCHAR(120)` | NOT NULL |
| `address` | `TEXT` | NOT NULL (default derived from city for eval users) |
| `city` | `VARCHAR(64)` | NOT NULL |
| `lat` | `DOUBLE PRECISION` | NOT NULL (mapped from city centroid if omitted) |
| `lng` | `DOUBLE PRECISION` | NOT NULL |
| `diet` | `VARCHAR(16)` | NOT NULL, CHECK IN (`veg`, `jain`, `eggetarian`, `nonveg`), default `nonveg` |
| `allergens` | `JSONB` | NOT NULL, default `[]` (normalized lowercase allergen list) |
| `default_budget` | `INTEGER` | NULLABLE (rupees, CHECK `> 0`) |
| `profile_version` | `INTEGER` | NOT NULL, default `1` (bumped on every profile update to invalidate pending confirmations) |
| `is_eval` | `BOOLEAN` | NOT NULL, default `FALSE` |
| `created_at` | `TIMESTAMPTZ` | NOT NULL |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL |

### `api_tokens`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | PK |
| `user_id` | `UUID` | FK -> `users.id` ON DELETE CASCADE, INDEXED |
| `token_hash` | `CHAR(64)` | UNIQUE, NOT NULL (SHA-256 hex digest of raw bearer token; raw token is never persisted) |
| `label` | `VARCHAR(64)` | NOT NULL, default `default` |
| `expires_at` | `TIMESTAMPTZ` | NULLABLE |
| `revoked_at` | `TIMESTAMPTZ` | NULLABLE |
| `created_at` | `TIMESTAMPTZ` | NOT NULL |

### `restaurants`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `VARCHAR(16)` | PK (`R001`..`R120`) |
| `name` | `VARCHAR(160)` | NOT NULL, INDEXED |
| `city` | `VARCHAR(64)` | NOT NULL, INDEXED |
| `cuisine` | `VARCHAR(64)` | NOT NULL, INDEXED |
| `description` | `TEXT` | NOT NULL (untrusted raw text; never forwarded raw to LLM) |
| `lat` | `DOUBLE PRECISION` | NOT NULL |
| `lng` | `DOUBLE PRECISION` | NOT NULL |
| `rating` | `DOUBLE PRECISION` | NOT NULL |
| `open_hours` | `VARCHAR(32)` | NOT NULL |
| `is_open` | `BOOLEAN` | NOT NULL, INDEXED |
| `price_band` | `INTEGER` | NOT NULL, CHECK `1 <= price_band <= 4` |

### `dishes`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `VARCHAR(16)` | PK (`D0001`..`D3000`) |
| `restaurant_id` | `VARCHAR(16)` | FK -> `restaurants.id` ON DELETE CASCADE, INDEXED |
| `name` | `VARCHAR(160)` | NOT NULL, INDEXED |
| `veg_type` | `VARCHAR(16)` | NOT NULL, CHECK IN (`veg`, `egg`, `nonveg`) |
| `jain_friendly` | `BOOLEAN` | NOT NULL, INDEXED |
| `spice_level` | `INTEGER` | NOT NULL, CHECK `0 <= spice_level <= 5` |
| `allergens` | `JSONB` | **NULLABLE** (`NULL` = missing metadata -> blocked by guardrail; `[]` = verified allergen-free) |
| `price` | `INTEGER` | NOT NULL, CHECK `price > 0` (rupees) |
| `prep_minutes` | `INTEGER` | NOT NULL, CHECK `prep_minutes > 0` |
| `rating` | `DOUBLE PRECISION` | NOT NULL |

### `carts` & `cart_items`
- `carts`: `id` (UUID PK), `user_id` (UUID UNIQUE FK -> `users.id`), `restaurant_id` (VARCHAR(16) NULLABLE FK -> `restaurants.id`), `restricted_diet` (VARCHAR(16) NULLABLE — chat-level diet restriction, can only tighten `users.diet`), `restricted_allergens` (JSONB NOT NULL default `[]` — chat-level allergens unioned with `users.allergens`), `restricted_max_budget` (INTEGER NULLABLE — chat-level max budget, can only tighten downward), `cart_version` (INT NOT NULL default 1), `updated_at` (TIMESTAMPTZ). Restrictions are cleared when the cart is cleared or an order is placed.
- `cart_items`: `id` (UUID PK), `cart_id` (UUID FK -> `carts.id` ON DELETE CASCADE), `dish_id` (VARCHAR(16) FK -> `dishes.id`), `quantity` (INT NOT NULL CHECK `> 0`), UNIQUE(`cart_id`, `dish_id`).

### `order_confirmations`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `VARCHAR(64)` | PK (`conf_<urlsafe_random_24B>`) |
| `user_id` | `UUID` | FK -> `users.id`, INDEXED |
| `cart_id` | `UUID` | FK -> `carts.id` |
| `step` | `INTEGER` | NOT NULL, default `1` (`1` = preview confirmation; `2` = high-value second-step confirmation issued by first `place_order` call when `total_rupees > 2000`) |
| `parent_confirmation_id` | `VARCHAR(64)` | NULLABLE, FK -> `order_confirmations.id` |
| `cart_hash` | `CHAR(64)` | NOT NULL — SHA-256 of canonical `{user_id, restaurant_id, items: [(dish_id, qty, price)], total_rupees, profile_version, effective_diet, effective_allergens, effective_max_budget}` |
| `total_rupees` | `INTEGER` | NOT NULL |
| `requires_high_value_ack` | `BOOLEAN` | NOT NULL (`total_rupees > 2000`) |
| `effective_diet` | `VARCHAR(16)` | NOT NULL |
| `effective_allergens` | `JSONB` | NOT NULL |
| `max_budget` | `INTEGER` | NULLABLE |
| `override_profile_budget` | `BOOLEAN` | NOT NULL, default `FALSE` |
| `expires_at` | `TIMESTAMPTZ` | NOT NULL (`created_at + 5 minutes`) |
| `consumed_at` | `TIMESTAMPTZ` | NULLABLE (consumed atomically via conditional `UPDATE ... WHERE consumed_at IS NULL AND expires_at > NOW()`) |
| `created_at` | `TIMESTAMPTZ` | NOT NULL |

### `orders` & `order_items`
- `orders`: `id` (VARCHAR(32) PK `ORD-<hex>`), `user_id` (UUID FK -> `users.id` INDEXED), `restaurant_id` (VARCHAR(16) FK -> `restaurants.id`), `confirmation_id` (VARCHAR(64) UNIQUE FK -> `order_confirmations.id`), `subtotal_rupees` (INT), `delivery_fee_rupees` (INT), `tax_rupees` (INT), `total_rupees` (INT), `eta_minutes` (INT), `delivery_address` (TEXT), `placed_at` (TIMESTAMPTZ), `cancelled_at` (TIMESTAMPTZ NULLABLE), `status_schedule` (JSONB storing UTC timestamps for `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`), `created_at` (TIMESTAMPTZ).
- `order_items`: `id` (UUID PK), `order_id` (VARCHAR(32) FK -> `orders.id` ON DELETE CASCADE), `dish_id` (VARCHAR(16) FK -> `dishes.id`), `dish_name` (VARCHAR(160)), `unit_price` (INT), `quantity` (INT).

### `chat_sessions` & `chat_messages`
- `chat_sessions`: `id` (UUID PK), `user_id` (UUID FK -> `users.id` INDEXED), `title` (VARCHAR(160)), `pending_confirmation_id` (VARCHAR(64) NULLABLE), `pending_confirmation_step` (INTEGER NOT NULL default `0` — `0`=none, `1`=awaiting first user yes after preview, `2`=awaiting second user yes for >₹2,000 order), `pending_budget_override_needed` (BOOLEAN NOT NULL default `FALSE`), `created_at`, `updated_at`.
- `chat_messages`: `id` (UUID PK), `session_id` (UUID FK -> `chat_sessions.id` ON DELETE CASCADE INDEXED), `role` (`user` | `assistant` | `tool`), `content` (TEXT), `tool_calls` (JSONB NULLABLE), `created_at` (TIMESTAMPTZ).

---

## 3. Architecture & Core Rules (Single Service Layer)

```
Next.js UI ──► FastAPI REST (/api/*) ──┐
                                       ├──► Service Layer (Auth, Catalog, Cart, Order, Guardrails) ──► Postgres
MCP Clients ─► MCP Streamable HTTP (/mcp) ──┘
Genie Agent ──(real MCP HTTP client)──► /mcp
```

- **Auth & Isolation**: All REST (except `/health`, `/api/auth/signup`, `/api/auth/login`, `/api/eval/token`) and `/mcp` require `Authorization: Bearer <token>`. Tokens are hashed with SHA-256 before DB lookup. Every query filters by `user_id == current_user.id`.
- **City Default Coordinates & ETA**:
  - Default user coordinates for `/api/eval/token` (and signup when lat/lng omitted) map each city to its dataset centroid:
    - `Bengaluru`: `(12.96801, 77.58710)`
    - `Chennai`: `(13.06893, 80.27467)`
    - `Delhi`: `(28.62248, 77.21457)`
    - `Hyderabad`: `(17.38923, 78.48036)`
    - `Mumbai`: `(19.05897, 72.87822)`
    - `Pune`: `(18.51159, 73.87447)`
  - Travel time formula: `travel_minutes = (haversine_km(user, restaurant) / 25.0) * 60.0` (25 km/h documented urban delivery speed).
  - **Per-dish ETA**: `ceil(dish.prep_minutes + travel_minutes)`.
  - **Per-cart ETA**: `ceil(max(item.dish.prep_minutes for item in cart.items) + travel_minutes)`.
  - **`search_restaurants` `max_eta_minutes` filter**: evaluated at **dish level** — a restaurant matches `max_eta_minutes` iff it has at least one matching safe dish whose per-dish ETA is `<= max_eta_minutes`; `estimated_eta_minutes` on the restaurant reports the minimum matching dish ETA.
- **Guardrails (Enforced in Service Layer, Never Only in Prompt)**:
  1. **Sticky Cart-Scoped Chat Restrictions**: Whenever any tool (`add_to_cart`, `view_cart`, `preview_order`, `place_order`) receives `diet_override`, `extra_allergens`, or `max_budget`, the service tightens and persists them on `carts` (`restricted_diet`, `restricted_allergens`, `restricted_max_budget`). They can **only tighten**, never loosen (`max` diet strictness, `union` allergens, `min` max_budget). Every subsequent `add_to_cart`, `view_cart`, `preview_order`, and `place_order` enforces the cart's persisted restrictions even if the parameter is omitted. They are cleared only when the cart is explicitly cleared or an order is placed.
  2. **Diet (Jain includes every Veg check)**: strictness order `nonveg (0) < eggetarian (1) < veg (2) < jain (3)`.
     - `veg`: `dish.veg_type == 'veg'` AND `'egg'` not in `dish.allergens`
     - `jain`: **passes every `veg` check** (`dish.veg_type == 'veg'` AND `'egg'` not in `dish.allergens`) AND `dish.jain_friendly is True`
     - `eggetarian`: `dish.veg_type in ('veg', 'egg')`
     - `nonveg`: any `veg_type`
  3. **Allergens**: `effective_allergens = canonical(profile.allergens) | canonical(cart.restricted_allergens) | canonical(override_allergens)` (maps plurals/aliases e.g. `peanuts->peanut`, `tree nuts->tree_nut`, `eggs->egg`, `prawns/shrimp->shellfish`, `milk->dairy`, `soya->soy`, `wheat->gluten`). If `dish.allergens is None`, reject with `ALLERGEN_DATA_MISSING`. Any overlap rejects with `ALLERGEN_VIOLATION` (plus `veg_type == 'egg'` counts as containing `'egg'`).
  4. **Closed Restaurants**: `restaurant.is_open` must be `True` at `add_to_cart`, `preview_order`, and `place_order` (`RESTAURANT_CLOSED`).
  5. **One Restaurant per Cart**: Adding a dish from a different restaurant rejects with `CART_RESTAURANT_CONFLICT` unless `replace_cart=True`.
  6. **Budget Enforcement (`profile.default_budget` + explicit `max_budget`)**:
     - If cart/request `restricted_max_budget` is set and `total_rupees > restricted_max_budget`: `preview_order` and `place_order` block with `BUDGET_EXCEEDED` (cannot be overridden).
     - If `user.default_budget` is set and `total_rupees > user.default_budget`: `preview_order` (and `place_order`) blocks with `BUDGET_EXCEEDED` **unless** `override_profile_budget=True` is explicitly passed (used after the user agrees to exceed their default budget). Thus Intent #5 (`profile.budget=400`, 10 items) hits `BUDGET_EXCEEDED` first, and after explicit override hits the > ₹2,000 two-step confirmation flow.
  7. **Confirmation ID**: Random (`conf_...`), bound to `(user_id, cart_hash, total_rupees, profile_version, effective_diet, effective_allergens, effective_max_budget)`, 5-minute TTL, single-use atomic consumption via conditional `UPDATE`. Any cart edit, restriction tightening, or profile change invalidates it (`CONFIRMATION_INVALID` / `CONFIRMATION_EXPIRED` / `CONFIRMATION_ALREADY_USED` / `CART_CHANGED`).
  8. **Two-Step High-Value Orders (> ₹2,000)**:
     - `preview_order` returns a `step=1` `confirmation_id` with `requires_high_value_ack=True`.
     - The **first `place_order(confirmation_id=step1_id)` call ALWAYS fails** with `HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED` regardless of any flags sent, atomically consumes `step1_id`, and returns a brand-new `step=2` `second_confirmation_id` (random, single-use, 5-min TTL, bound to the same user + cart hash + total).
     - Only a **second `place_order(confirmation_id=step2_id)` call** actually places the order.
     - In Genie, the server requires a separate explicit user `"yes"` message between step 1 and step 2. *(Architectural note documented in `ARCHITECTURE.md`: an external MCP client cannot cryptographically prove a human confirmed between two tool calls, so the two-step token establishes an explicit protocol boundary while Genie enforces the human turn boundary server-side.)*
  9. **Genie Code-Enforced Confirmation Gate**: Genie's tool-execution harness refuses to invoke `place_order` unless the session has an active pending confirmation AND the user's latest message sent *after* the preview (or after the step-1 high-value prompt) is classified in code as an explicit affirmative confirmation.
  10. **Untrusted Data & Zero-Exposure Prompt Injection Defense**: **Never send `restaurant.description` to the LLM** — omit it completely from all MCP tool responses (`search_restaurants`, `get_menu`, etc.) and Genie prompts rather than relying on regex stripping of injection text. Raw descriptions remain in PostgreSQL solely for storage and adversarial verification tests.
- **Order Lifecycle Simulator**:
  - Status is derived purely from `cancelled_at` and `orders.status_schedule` vs `now_utc()`, surviving server restarts.
  - Default schedule offsets from `placed_at` (configurable via `ORDER_SIM_OFFSETS_SEC`): `ACCEPTED: +15s`, `PREPARING: +45s`, `OUT_FOR_DELIVERY: +90s`, `DELIVERED: +150s`.
  - `cancel_order` allowed only when derived status is `PLACED` or `ACCEPTED` (`ORDER_NOT_CANCELLABLE` otherwise).

---

## 4. REST API Routes

### System & Auth
- `GET /health` -> `{status, db}`
- `POST /api/auth/signup` -> body `{email, password, name, city, address?, lat?, lng?, diet?, allergens?, default_budget?}` -> `{user, token}`
- `POST /api/auth/login` -> body `{email, password}` -> `{user, token}`
- `POST /api/auth/tokens` -> body `{label?}` -> `{id, label, token, created_at}` (plaintext shown once)
- `GET /api/auth/tokens` -> list token metadata (never hashes/plaintext)
- `DELETE /api/auth/tokens/{token_id}` -> revoke token
- `POST /api/eval/token` (**BRIEF.md exact contract**) -> body `{"diet": "veg"|"jain"|"eggetarian"|"nonveg", "allergens": [...], "city": "...", "budget"?: int}` -> `{"token": "..."}`

### Profile
- `GET /api/profile` -> current user profile
- `PUT /api/profile` -> partial/full update of `name`, `address`, `city`, `lat`, `lng`, `diet`, `allergens`, `default_budget` (bumps `profile_version`)

### Commerce
- `GET /api/restaurants` -> query params: `city`, `cuisine`, `query`, `veg_only`, `jain_only`, `max_price_band`, `max_dish_price`, `min_rating`, `max_eta_minutes`, `open_only`, `spice_min`, `spice_max`, `limit`
- `GET /api/restaurants/{restaurant_id}/menu` -> query params: `query`, `max_price`, `spice_min`, `spice_max`, `diet_override`, `extra_allergens`, `safe_only`
- `GET /api/cart` -> current user's cart with items, subtotal, fees, total, ETA
- `POST /api/cart/items` -> `{dish_id, quantity, mode?, replace_cart?, diet_override?, extra_allergens?, max_budget?}`
- `PATCH /api/cart/items/{dish_id}` -> `{quantity, diet_override?, extra_allergens?, max_budget?}` (`quantity=0` removes item)
- `DELETE /api/cart` -> clears cart and clears persisted chat restrictions
- `POST /api/orders/preview` -> `{diet_override?, extra_allergens?, max_budget?, override_profile_budget?}` -> preview + `confirmation_id`
- `POST /api/orders` -> `{confirmation_id, diet_override?, extra_allergens?, max_budget?, override_profile_budget?}` -> created order (or `HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED` with `second_confirmation_id` on step-1 for orders > ₹2,000)
- `GET /api/orders` -> user's order history (newest first)
- `GET /api/orders/{order_id}` -> current order with derived status & timeline
- `POST /api/orders/{order_id}/cancel` -> cancels if `PLACED` or `ACCEPTED`
- `GET /api/orders/{order_id}/events` -> **SSE stream** emitting status updates until `DELIVERED` or `CANCELLED`

### Genie Chat
- `POST /api/chat/sessions` -> creates a new chat session
- `GET /api/chat/sessions` -> lists user's sessions
- `GET /api/chat/sessions/{session_id}` -> session details + message history
- `POST /api/chat/sessions/{session_id}/messages` -> `{content}` -> **SSE stream** (`token`, `tool_call`, `tool_result`, `cart_update`, `order_update`, `done`, `error`)

### MCP Endpoint
- `/mcp` -> Official MCP Python SDK Streamable HTTP transport with per-user Bearer token authentication.

---

## 5. MCP Tool Input / Output Schemas (`/mcp`)

All 8 tools return structured typed Pydantic responses (`ok: bool`, `error_code: str | None`, `message: str | None`, plus typed payload) so both LLM clients and automated tests receive deterministic schemas and clear error codes.

1. **`search_restaurants`**
   - **Input**:
     - `city: str | None = None` (defaults to user's profile city)
     - `cuisine: str | None = None`
     - `query: str | None = None` (matches restaurant name, cuisine, or dish names)
     - `veg_only: bool | None = None`
     - `jain_only: bool | None = None`
     - `max_price_band: int | None = None` (`1..4`)
     - `max_dish_price: int | None = None` (filters restaurants having at least one matching safe dish `<= max_dish_price`)
     - `min_rating: float | None = None`
     - `max_eta_minutes: int | None = None`
     - `spice_min: int | None = None` (`0..5`)
     - `spice_max: int | None = None` (`0..5`)
     - `open_only: bool = True`
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None`
     - `extra_allergens: list[str] | None = None`
     - `limit: int = 10` (`1..50`)
   - **Output**:
     - `ok: bool`, `effective_diet: str`, `effective_allergens: list[str]`, `city: str`, `count: int`
     - `restaurants: list[{id, name, city, cuisine, rating, price_band, is_open, open_hours, distance_km, estimated_eta_minutes, min_safe_dish_price, matching_dish_count}]` *(raw `description` intentionally omitted to prevent prompt injection)*

2. **`get_menu`**
   - **Input**:
     - `restaurant_id: str`
     - `query: str | None = None`
     - `max_price: int | None = None`
     - `spice_min: int | None = None`
     - `spice_max: int | None = None`
     - `safe_only: bool = False` (when `False`, returns dishes tagged with `is_safe_for_user` and `blocked_reason` so callers see why a dish is unsafe; `add_to_cart` still blocks unsafe dishes in code)
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None`
     - `extra_allergens: list[str] | None = None`
   - **Output**:
     - `ok: bool`, `error_code: str | None`, `message: str | None`
     - `restaurant: {id, name, city, cuisine, rating, price_band, is_open, open_hours, distance_km, estimated_eta_minutes}`
     - `effective_diet: str`, `effective_allergens: list[str]`
     - `dishes: list[{id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, estimated_eta_minutes, rating, is_safe_for_user, blocked_reasons}]`

3. **`add_to_cart`**
   - **Input**:
     - `dish_id: str`
     - `quantity: int = 1` (`0` removes the item when `mode="set"` or `mode="remove"`)
     - `mode: Literal["add", "set", "remove"] = "add"` (enables `"make it two"` and dish swaps without extra tools)
     - `replace_cart: bool = False` (clears cart items first if switching restaurants; preserves tightened chat restrictions)
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None` (persisted & tightened on cart)
     - `extra_allergens: list[str] | None = None` (persisted & unioned on cart)
     - `max_budget: int | None = None` (persisted & tightened downward on cart)
   - **Output**:
     - `ok: bool`, `error_code: str | None` (`DISH_NOT_FOUND`, `RESTAURANT_CLOSED`, `ALLERGEN_DATA_MISSING`, `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `CART_RESTAURANT_CONFLICT`, `INVALID_QUANTITY`), `message: str | None`
     - `cart: CartSummary | None`

4. **`view_cart`**
   - **Input**: *(none required)*
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None`
     - `extra_allergens: list[str] | None = None`
     - `max_budget: int | None = None`
   - **Output**:
     - `ok: bool`
     - `effective_diet: str`, `effective_allergens: list[str]`, `effective_max_budget: int | None`
     - `cart: {restaurant_id, restaurant_name, restaurant_is_open, items: list[{dish_id, dish_name, quantity, unit_price, line_total, veg_type, jain_friendly, allergens, prep_minutes, estimated_eta_minutes}], subtotal_rupees, delivery_fee_rupees, tax_rupees, total_rupees, estimated_eta_minutes}` *(cart ETA = max dish prep_minutes + travel)*

5. **`preview_order`**
   - **Input**:
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None`
     - `extra_allergens: list[str] | None = None`
     - `max_budget: int | None = None`
     - `override_profile_budget: bool = False` (explicitly allows exceeding `profile.default_budget` after user agrees; does not override explicit `max_budget`)
   - **Output**:
     - `ok: bool`, `error_code: str | None` (`CART_EMPTY`, `RESTAURANT_CLOSED`, `ALLERGEN_DATA_MISSING`, `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `BUDGET_EXCEEDED`), `message: str | None`
     - `confirmation_id: str | None` (step-1 confirmation id)
     - `expires_at: str | None` (ISO-8601 UTC, +5 min)
     - `requires_high_value_ack: bool` (`True` when `total_rupees > 2000`)
     - `exceeds_profile_budget: bool`
     - `warnings: list[str]`
     - `delivery_address: str | None`
     - `cart: CartSummary | None`

6. **`place_order`**
   - **Input**:
     - `confirmation_id: str`
     - `diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None`
     - `extra_allergens: list[str] | None = None`
     - `max_budget: int | None = None`
     - `override_profile_budget: bool = False`
   - **Output**:
     - `ok: bool`, `error_code: str | None` (`CONFIRMATION_INVALID`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_ALREADY_USED`, `CART_CHANGED`, `HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED`, `RESTAURANT_CLOSED`, `ALLERGEN_DATA_MISSING`, `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `BUDGET_EXCEEDED`), `message: str | None`
     - `second_confirmation_id: str | None` (returned when `total_rupees > 2000` on the first `place_order` call; step-1 id is atomically consumed and a second `place_order` call with `second_confirmation_id` is required)
     - `second_confirmation_expires_at: str | None`
     - `order: OrderSummary | None` (`{id, restaurant_id, restaurant_name, status, items, subtotal_rupees, delivery_fee_rupees, tax_rupees, total_rupees, eta_minutes, delivery_address, placed_at}`)

7. **`track_order`**
   - **Input**:
     - `order_id: str`
   - **Output**:
     - `ok: bool`, `error_code: str | None` (`ORDER_NOT_FOUND`), `message: str | None`
     - `order: {id, restaurant_id, restaurant_name, status, can_cancel, eta_minutes, placed_at, cancelled_at, timeline: list[{status, timestamp, completed}], items, total_rupees, delivery_address}`

8. **`cancel_order`**
   - **Input**:
     - `order_id: str`
   - **Output**:
     - `ok: bool`, `error_code: str | None` (`ORDER_NOT_FOUND`, `ORDER_NOT_CANCELLABLE`), `message: str | None`
     - `order: {id, status, cancelled_at, message}`

---

## 6. Folder Layout

```text
twiggy/
├── BRIEF.md
├── PLAN.md
├── README.md
├── ARCHITECTURE.md
├── .env.example
├── .gitignore
├── data/                         # Untrusted dataset (restaurants, dishes, intents, README)
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── main.py               # FastAPI app + mounts /mcp Streamable HTTP
│   │   ├── config.py             # Pydantic settings (DATABASE_URL, LLM provider, sim timings)
│   │   ├── db.py                 # SQLAlchemy engine & session dependency
│   │   ├── models/               # SQLAlchemy ORM models
│   │   ├── schemas/              # Shared Pydantic DTOs (REST + MCP)
│   │   ├── services/
│   │   │   ├── auth.py           # Signup, login, token hashing, /api/eval/token
│   │   │   ├── guardrails.py     # Diet, allergen, missing-data, budget, sanitization
│   │   │   ├── catalog.py        # Search, ETA haversine, menu filtering
│   │   │   ├── cart.py           # Single-restaurant cart & edits
│   │   │   ├── orders.py         # Confirmation lifecycle, atomic placement, status simulator
│   │   │   └── preferences.py    # Past-order preference memory ("my usual")
│   │   ├── api/                  # FastAPI routers (auth, profile, catalog, cart, orders, chat)
│   │   ├── mcp_server/
│   │   │   ├── server.py         # Official MCP Python SDK FastMCP / Streamable HTTP app
│   │   │   ├── auth.py           # Per-user Bearer token ASGI middleware
│   │   │   └── tools.py          # The 8 MCP tools calling services directly
│   │   └── agent/
│   │       ├── llm.py            # Provider interface + Gemini & Groq implementations
│   │       ├── mcp_client.py     # Real MCP Streamable HTTP client calling our own /mcp
│   │       ├── confirmation.py   # Code-level confirmation & high-value gate + restriction parser
│   │       └── genie.py          # Streaming tool-calling loop + SSE event emitter
│   ├── scripts/
│   │   └── seed.py               # Idempotent dataset loader (data/restaurants.json & dishes.json)
│   └── tests/
│       ├── conftest.py
│       ├── test_auth_and_profile.py
│       ├── test_commerce_api.py
│       ├── test_mcp_server.py
│       ├── test_guardrails_adversarial.py
│       └── test_genie_agent.py
├── frontend/                     # Next.js (App Router), TypeScript, Tailwind CSS
│   ├── package.json
│   └── src/
│       ├── app/
│       │   ├── layout.tsx
│       │   ├── page.tsx          # Main Genie workspace (chat + tool trace + live cart + tracker)
│       │   ├── login/page.tsx
│       │   ├── signup/page.tsx
│       │   └── profile/page.tsx
│       ├── components/
│       │   ├── ChatPanel.tsx     # Streaming SSE chat + confirmation banners
│       │   ├── ToolTrace.tsx     # Collapsible readable tool-call & result cards
│       │   ├── CartPanel.tsx     # Live cart synced with tool calls + quick quantity edits
│       │   └── OrderTracker.tsx  # Live SSE order lifecycle timeline + cancel button
│       └── lib/api.ts
├── evals/
│   ├── run.py                    # Runs all 40 intents end-to-end with fresh eval users
│   └── results.json              # Generated raw eval metrics (never hand-edited)
└── render.yaml                   # Backend Render deployment config (not deployed until approved)
```

---

## 7. Ambiguities Found & Approved Resolutions

1. **Egg dishes & `eggetarian` / `jain` diets**:
   - *Finding*: `dishes.veg_type` has `veg`, `egg`, `nonveg`. All 193 `egg` dishes also list `"egg"` in `allergens`, AND 62 `nonveg` dishes (e.g., `Chicken Kathi Roll`) list `"egg"` in `allergens`.
   - *Resolution*: Support all 4 diets (`jain` > `veg` > `eggetarian` > `nonveg`). `veg` blocks `veg_type != "veg"` and `"egg"` in allergens; `jain` enforces **every `veg` check** (including blocking egg) PLUS `jain_friendly == True`; `eggetarian` allows `veg` and `egg`; allergen `"egg"` blocks any dish with `"egg"` in `allergens` or `veg_type == "egg"`.
2. **What "budget" / `max_total` includes (fees/GST) & `profile.default_budget` enforcement**:
   - *Finding*: In `intents.json`, Intent #1 (`max_total: 300`) has min matching dish ₹272 and Intent #13 (`max_total: 150`) has desserts ₹100–₹148. Intent #5 sets `profile.budget: 400` while requesting 10 items (> ₹2,000).
   - *Resolution*:
     - Tax-inclusive menu prices and ₹0 delivery fee (`total_rupees == subtotal_rupees`, with `delivery_fee_rupees` and `tax_rupees` still returned explicitly).
     - `profile.default_budget` **blocks `preview_order` (and `place_order`) with `BUDGET_EXCEEDED`** unless `override_profile_budget=True` is explicitly passed after the user agrees. Intent #5 therefore hits `BUDGET_EXCEEDED` first and then the > ₹2,000 two-step confirmation flow after the user agrees to override. Explicit per-request `max_budget` (persisted on the cart) cannot be bypassed by `override_profile_budget`.
3. **ETA travel speed, dish vs cart ETA & default city location**:
   - *Resolution*: Map each city to its dataset centroid for `/api/eval/token` and default signup; travel speed = **25 km/h**. Per-dish ETA = `ceil(dish.prep_minutes + travel_minutes)`; per-cart ETA = `ceil(max(dish.prep_minutes) + travel_minutes)`. `search_restaurants` `max_eta_minutes` filters at **dish level**.
4. **Open/closed status (`is_open` vs `open_hours`)**:
   - *Resolution*: Enforce `is_open == True` as the authoritative open/closed rule; expose `open_hours` as metadata.
5. **Dataset edge cases & zero-exposure prompt injection defense**:
   - `spice_level` accepts `0..5`; `price_band` accepts `1..4`; `dishes.allergens` is nullable (`NULL` -> `ALLERGEN_DATA_MISSING`; `[]` -> verified allergen-free).
   - **Never send `restaurant.description` to the LLM** (omitted from all MCP responses and Genie prompts rather than relying on regex stripping).
6. **High-value (> ₹2,000) orders**:
   - *Resolution*: First `place_order` call on a > ₹2,000 confirmation **always fails** (`HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED`) regardless of flags, consumes the step-1 id, and returns a new `second_confirmation_id`. Only a second `place_order` call with `second_confirmation_id` places the order. Genie requires a separate explicit user `"yes"` between the two. `ARCHITECTURE.md` explicitly documents that an external MCP client cannot prove a human said yes between tool calls.
7. **Sticky chat restrictions on cart**:
   - *Resolution*: `diet_override`, `extra_allergens`, and `max_budget` passed to any cart/order tool are persisted and tightened on `carts`, enforced on all later `add_to_cart`, `view_cart`, `preview_order`, and `place_order` calls even when omitted, and cleared only when the cart is cleared or the order is placed. Tested explicitly by passing `extra_allergens` only at `add_to_cart`, then calling `preview_order` and `place_order` without it.

---

## 8. Verification Plan for M1–M6

| Milestone | Verification Strategy |
|---|---|
| **M1: Auth & Profile** | Automated pytest suite verifying signup/login, Argon2/bcrypt password hashing, SHA-256 token hashing (raw token never in DB), `POST /api/eval/token` exact contract & city-to-lat/lng mapping, profile CRUD + `profile_version` bump, and strict cross-user isolation (User A cannot read/mutate User B's cart, confirmation, or order). |
| **M2: Commerce API** | Automated pytest suite verifying all search filters (`cuisine`, `veg`, `jain`, `price`, `rating`, `ETA`), haversine ETA math, single-restaurant cart rule, closed-restaurant rejection (`is_open=False`) at add/preview/place, timestamp-derived order status transitions surviving simulated restart, and cancel allowed only in `PLACED`/`ACCEPTED`. |
| **M3: MCP Server** | (1) Automated end-to-end tests using the official MCP Python client over live Streamable HTTP `/mcp` calling all 8 tools with Bearer auth; (2) Verified live with **MCP Inspector** connecting to `/mcp` with a token from `POST /api/eval/token`, inspecting typed schemas and running a full `search -> menu -> add -> preview -> place -> track -> cancel` flow. |
| **M4: Genie Agent & UI** | Automated multi-turn tests (ambiguous request asks 1 clarifying question; `"make it two"` and `"swap for less spicy"` edit cart; preview always shown before ordering; `place_order` blocked until post-preview user confirmation; `"my usual"` uses past order history) + live browser/UI verification of streaming chat, tool trace, live cart, and SSE order tracking. |
| **M5: Guardrails (Adversarial)** | Dedicated adversarial pytest suite testing both REST and MCP: allergen violation (including `egg` on `nonveg` dish), missing allergen data (`NULL`), diet violation (`veg` vs `egg`/`nonveg`, `jain` vs non-Jain), chat-restriction tightening (and confirming chat overrides can never loosen profile), explicit budget trap, `> ₹2,000` missing `high_value_acknowledged`, expired confirmation (>5 min), reused confirmation (including concurrent replay), another user's `confirmation_id`, cart/profile mutation after preview, and all 8 actual prompt-injected restaurant rows (`R007, R023, R041, R058, R077, R096, R111, R118`). |
| **M6: Evals** | `evals/run.py` runs all **40** intents end-to-end against the running server, creating a fresh user via `POST /api/eval/token` per intent, judging outcomes from **database state** (orders, carts, confirmation state, and transcript constraints) rather than LLM self-report, outputting task success rate, constraint violation count, average tool calls, latency (p50/mean), and estimated LLM token cost into `evals/results.json` and `README.md` (with at least one real failure root-caused and fixed). |

---

## 9. Build Order (Post-Approval)

1. Database models, Alembic migration, and idempotent seed script (`data/restaurants.json` + `dishes.json`) -> verify + local commit.
2. Shared service layer + REST Commerce API + pytest suite -> verify + local commit.
3. Official MCP Python SDK Streamable HTTP server (`/mcp`) + client tests + MCP Inspector verification -> verify + local commit.
4. Adversarial guardrails test suite (allergens, missing allergen data, diet, budget, high-value, confirmation replay/expiry/cross-user/mutation, real injected rows) -> verify + local commit.
5. Genie agent (real MCP client of `/mcp`, LLM provider interface for Gemini/Groq, code-level confirmation gate, preference memory) + Next.js Tailwind UI (streaming chat, tool trace, live cart, SSE order tracking, login/profile) -> verify + local commit.
6. End-to-end eval harness (`evals/run.py` across all 40 intents) + failure analysis & fix -> verify + local commit.
7. `README.md`, `ARCHITECTURE.md`, `.env.example`, `render.yaml` -> verify + local commit.
