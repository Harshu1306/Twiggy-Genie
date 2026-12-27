# Twiggy Genie

**Order food just by asking.**

Twiggy Genie is an AI-powered food delivery commerce backend, authenticated **MCP Streamable HTTP server (`/mcp`)**, and **Genie** conversational ordering web app across **6 Indian cities** (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`) with **120 restaurants** and **3,000 dishes**.

Built from [BRIEF.md](BRIEF.md) with a single shared service layer behind both REST and MCP so every dietary, allergen, budget, cross-city, confirmation, and prompt-injection guardrail is enforced in server code.

---

## Live Deployed URLs

Both the Next.js frontend and FastAPI commerce/MCP backend are deployed via `vercel.json`:

- **Genie Web App (Frontend)**: https://twiggy-genie-ten-cyan.vercel.app (click **Launch Fresh Demo Session** or create an account)
- **Commerce API (Backend)**: https://twiggy-genie-ten-cyan.vercel.app/api (Health check: `GET https://twiggy-genie-ten-cyan.vercel.app/health`)
- **MCP Endpoint (Streamable HTTP)**: `https://twiggy-genie-ten-cyan.vercel.app/mcp`

---

## How It Works

```mermaid
flowchart TD
    A["You ask for food"] --> B["Genie searches via /mcp"]
    B --> C["Adds your choice to cart"]
    C --> D["Calls preview_order (confirmation_id)"]
    D --> E{"Explicit confirmation?"}
    E -->|Yes| F["Places order via /mcp"]
    E -->|No| C
```

### Key Capabilities
- Search restaurants and menus with cuisine, veg/Jain, price, rating, spice, and dish-level delivery ETA filters
- Hard-block allergens (including untracked allergens where safety cannot be verified), diet violations, closed restaurants, and cross-city orders in server code
- Enforce explicit budgets before cart mutations and require explicit approval to override profile default budgets
- Require server-issued single-use confirmation IDs before ordering, plus a separate second confirmation above ₹2,000
- Stream replies with a live tool-call trace, preference memory (`"my usual"`), and restart-safe SSE order tracking (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` or `CANCELLED`)

---

## Tech Stack

- **Frontend**: Next.js 15 (App Router), TypeScript, Tailwind CSS
- **Backend**: Python 3.11+, FastAPI, SQLAlchemy 2.0, Alembic, official MCP Python SDK (`mcp>=2.0`, Streamable HTTP at `/mcp`)
- **Database**: PostgreSQL (Neon) in production, SQLite (`twiggy_local.db`) locally
- **LLM Providers**: `Groq` (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`) and `Gemini` (`gemini-2.5-flash`) behind a minimal `LLMProvider` interface
- **Deployment**: Vercel (`vercel.json`, `backend/vercel.json`) and Render (`render.yaml`)

---

## Local Setup & Running

### 1. Environment Variables
Copy `.env.example` to `.env` (gitignored) and add a Gemini or Groq API key (leave `DATABASE_URL` unset to use local SQLite):

```bash
cp .env.example .env
```

Set either `LLM_PROVIDER=gemini` + `GEMINI_API_KEY=...` or `LLM_PROVIDER=groq` + `GROQ_API_KEY=...`.

### 2. Start the Backend (Commerce API + `/mcp` Server)
```bash
cd backend
uv venv .venv
# macOS/Linux: source .venv/bin/activate  |  Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"

# Run Alembic migrations and seed all 120 restaurants + 3,000 dishes (idempotent)
alembic upgrade head
python -m scripts.seed

# Start FastAPI + /mcp server
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify health: `GET http://127.0.0.1:8000/health` → `{"status": "ok", "db": "connected"}`.

### 3. Start the Frontend (Genie Web App)
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

---

## Obtaining a Test Bearer Token (`POST /api/eval/token`)

### Option A: Automated Eval Endpoint (`POST /api/eval/token`)
Creates a fresh isolated user mapped to the city's default coordinates and returns a Bearer token usable for both REST and `/mcp`:

```bash
# Against deployed backend (or replace with http://127.0.0.1:8000 for local)
curl -s -X POST https://twiggy-genie-ten-cyan.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response:
```json
{"token": "twg_..."}
```

- Supported `diet` values: `"veg"`, `"jain"`, `"eggetarian"`, `"nonveg"`.
- Supported `city` values: `"Bengaluru"`, `"Mumbai"`, `"Delhi"`, `"Hyderabad"`, `"Chennai"`, `"Pune"`.
- Tracked dataset `allergens`: `"dairy"`, `"egg"`, `"gluten"`, `"peanut"`, `"shellfish"`, `"soy"`, `"tree_nut"`. Any untracked allergen (e.g., `"sesame"`, `"mustard"`) is persisted on the profile and safely blocks unverified dish recommendations, cart additions, previews, and orders until removed.
- Optional `budget`: positive whole number in ₹ (sets the user's `default_budget`).

### Option B: Account UI
Log in to the web app, open **Profile & MCP** (`/profile`), and generate or revoke personal MCP Bearer tokens.

---

## Connecting External MCP Clients (`/mcp`)

The Twiggy MCP server exposes **8 typed tools** over **Streamable HTTP** at `<BACKEND_URL>/mcp`, authenticated per user with `Authorization: Bearer YOUR_TOKEN`:

| Tool | Purpose |
|---|---|
| `search_restaurants` | Search open restaurants by city, cuisine, dish query, diet, price, rating, spice, and dish-level delivery ETA |
| `get_menu` | Fetch a restaurant's menu with per-dish ETA, spice level, allergens, price, and per-user safety flags |
| `add_to_cart` | Add, update quantity (`mode="set"`), or remove dishes while enforcing open restaurant, same-city, single-restaurant, diet, allergen, and explicit budget guardrails |
| `view_cart` | Inspect current cart items, subtotal/total in ₹, cart ETA (longest prep + travel), `cart_version`, and active restrictions |
| `preview_order` | Validate the cart against all guardrails and issue a single-use 5-minute `confirmation_id` bound to user, `profile_version`, `cart_version`, cart hash, and total |
| `place_order` | Place an order using a valid `confirmation_id`; orders above ₹2,000 always require a separate second confirmation ID (`HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED`) |
| `track_order` | Track an order's live restart-safe status and timeline (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED` or `CANCELLED`) |
| `cancel_order` | Cancel an order while it is in `PLACED` or `ACCEPTED` status |

### 1. MCP Inspector (CLI & Web UI)
List all 8 tools via Streamable HTTP:
```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-ten-cyan.vercel.app/mcp \
  --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" \
  --method tools/list
```

Example tool call:
```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-ten-cyan.vercel.app/mcp \
  --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" \
  --method tools/call \
  --tool-name search_restaurants \
  --tool-arg max_eta_minutes=30 \
  --tool-arg max_dish_price=300
```

Interactive Web UI:
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, set URL to `https://twiggy-genie-ten-cyan.vercel.app/mcp` (or `http://127.0.0.1:8000/mcp` locally), add header `Authorization: Bearer YOUR_TOKEN`, and click **Connect**.

### 2. Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json`)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-ten-cyan.vercel.app/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_TOKEN"
      }
    }
  }
}
```

### 3. Claude Desktop
In Claude Desktop (**Settings → Connectors → Add custom connector**, or `claude_desktop_config.json` via `mcp-remote`):
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://twiggy-genie-ten-cyan.vercel.app/mcp",
        "--header",
        "Authorization: Bearer YOUR_TOKEN"
      ]
    }
  }
}
```

---

## Running Tests

```bash
# Backend unit, API, live MCP client, adversarial guardrail, and Genie agent tests
cd backend
pytest -v
ruff check .

# Frontend unit tests, TypeScript & production build check
cd frontend
npm test
npm run build
```

---

## End-to-End Evaluation Results (M6)

Run all 40 intents from `data/intents.json` end to end (each with a fresh isolated user via `POST /api/eval/token`, judged strictly from database state — `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items` — never from model self-reports):

```bash
# Windows (PowerShell / cmd)
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0

# macOS / Linux
backend/.venv/bin/python evals/run.py --limit 40 --delay 2.0

# Optional: force a specific provider (gemini or groq) and output path
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0 --provider gemini --output evals/results.json
```

Raw per-intent results are saved verbatim in [evals/results.json](evals/results.json).

### Summary Metrics

| Run | Provider / Model | Intents | Task Success | Constraint Violations | Avg Tool Calls | Mean Latency | p50 Latency | Total Cost (USD) | Avg Cost / Intent |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Pre-Fix (Groq → Gemini fallback bug)** | `groq` / `openai/gpt-oss-120b` (+ fallback) | 40 | **23 / 40 (57.5%)** | **0** | 1.80 | 10,189.5 ms | 9,317.6 ms | \$0.023696 | \$0.000592 |
| **Latest Measured (`evals/results.json`)** | `groq` / `openai/gpt-oss-120b` (+ fallback) | 40 | **38 / 40 (95.0%)** | **0** | 2.85 | 10,122.1 ms | 8,191.6 ms | \$0.051698 | \$0.001292 |

### Real Failure Analysis, Root Causes & Fixes

1. **Genuine Eval Failure Fixed — Mid-turn Groq → Gemini fallback returned `HTTP 400 INVALID_ARGUMENT` (17/40 intents failed in Pre-Fix run)**:
   - **Symptom**: During the 40-intent run on the default 3-tier chain (`groq/openai/gpt-oss-120b` → `groq/openai/gpt-oss-20b` → `gemini/gemini-2.5-flash`), 17 intents failed right after `search_restaurants` with `The AI service is busy. Please try again shortly` (`23/40 = 57.5%`).
   - **Root Cause**: When Groq succeeded on round 1 (emitting a tool call without Gemini `raw_parts`) and hit `429 rate_limit_exceeded` on round 2, `FallbackLLMProvider` handed the message history to `GeminiProvider`. `GeminiProvider` serialized the prior Groq tool call as a `functionCall` part without a `thoughtSignature` (and emitted consecutive parallel `tool` results as separate `user` turns), which Gemini 2.5 rejects with `HTTP 400 INVALID_ARGUMENT` (`Function call is missing a thought_signature in functionCall parts`).
   - **Fix**: Updated `GeminiProvider.complete` in [backend/app/agent/llm.py](backend/app/agent/llm.py) to attach `"thoughtSignature": "skip_thought_signature_validator"` on synthetic cross-provider `functionCall` parts and group consecutive `role == "tool"` results into a single `user` turn with multiple `functionResponse` parts, plus added a regression test in [backend/tests/test_llm_resilience.py](backend/tests/test_llm_resilience.py). Re-running all 40 intents jumped task success from **23/40 (57.5%)** to **38/40 (95.0%)** with **0 constraint violations**.
2. **Earlier Failure Fixed — Re-calling `preview_order` on the `"yes"` confirmation turn (Intents #7, #21, #27, #35)**:
   - **Root Cause**: Turn 2 history replayed text turns without Turn 1's raw tool trace, causing the model to re-invoke `preview_order` before `place_order` and trip the server-side same-turn confirmation gate.
   - **Fix**: Updated `_build_system_prompt` and the deterministic confirmation fast path in [backend/app/agent/genie.py](backend/app/agent/genie.py) so explicit confirmation against an unchanged cart calls `place_order(confirmation_id="...")` directly without weakening the server-side confirmation gate.
3. **Remaining 2 Edge Cases in Latest 40-Intent Run (0 Constraint Violations)**:
   - **Intent #4** (*Delhi, `"something nice"`*): Genie asked a single clarifying question without mutating cart or placing an order, but included a second `?` inside a parenthetical example (`"...in the mood for? (e.g., a main dish, snack, or something light?)"`), tripping the harness's strict `content.count("?") == 1` check.
   - **Intent #5** (*Pune, `"order 10 paneer biryanis for the office"`*): The seeded dataset contains 0 Paneer Biryani dishes in Pune; Genie searched via MCP and truthfully reported unavailability with 0 hallucinated dishes and 0 constraint violations.

---

## Architecture & Design Docs

- [ARCHITECTURE.md](ARCHITECTURE.md) — system diagram, why `confirmation_id` lives in code, ask-vs-act policy, guardrails, ETA math, and restart-safe order lifecycle simulator
- [PLAN.md](PLAN.md) — database schema, REST API routes, MCP tool schemas, and dataset notes
- [BRIEF.md](BRIEF.md) — original project brief and evaluation checklist
