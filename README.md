# Twiggy Genie

AI-powered food delivery commerce backend, authenticated **MCP Streamable HTTP server (`/mcp`)**, and **Genie** conversational ordering web app across 6 Indian cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`).

Built from [BRIEF.md](BRIEF.md) with a single shared service layer behind both REST and MCP so every dietary, allergen, budget, confirmation, and prompt-injection guardrail is enforced in server code.

---

## Live URLs

> Deployment URLs will be added here after deployment to Render (backend) and Vercel (frontend).

- **Genie Web App (Frontend)**: `<to be added after Vercel deployment>`
- **Commerce API & MCP Server (Backend)**: `<to be added after Render deployment>`
- **MCP Endpoint (Streamable HTTP)**: `<BACKEND_URL>/mcp`

---

## Architecture & Key Design Docs

- [ARCHITECTURE.md](ARCHITECTURE.md) — system diagram, why `confirmation_id` lives in code (including the external-MCP human-approval boundary), how Genie decides to ask vs act, guardrails, ETA math, and restart-safe order lifecycle simulator.
- [PLAN.md](PLAN.md) — full database schema, REST API routes, MCP tool input/output schemas, and verified dataset findings.

---

## Tech Stack

- **Backend**: Python 3.11+, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL (Neon) / local SQLite, official MCP Python SDK (`mcp>=2.0`, Streamable HTTP at `/mcp`)
- **Frontend**: Next.js 15 (App Router), TypeScript, Tailwind CSS
- **Agent & LLM**: Real MCP Streamable HTTP client calling our own `/mcp` endpoint, behind a minimal `LLMProvider` interface (`Gemini` and `Groq`)
- **Deployment Config**: `render.yaml` (Render backend), Vercel (Next.js frontend in `frontend/`)

---

## Local Setup & Running

### 1. Environment Variables
Copy `.env.example` to `.env` (gitignored) and configure your LLM key (and optionally `DATABASE_URL` for Neon Postgres; leave `DATABASE_URL` unset to use local SQLite `twiggy_local.db`):

```bash
cp .env.example .env
```

Set either `LLM_PROVIDER=gemini` + `GEMINI_API_KEY=...` or `LLM_PROVIDER=groq` + `GROQ_API_KEY=...`.

### 2. Backend (API + `/mcp` Server)
```bash
cd backend
uv venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
uv pip install -e ".[dev]"

# Run Alembic migrations and seed all 120 restaurants + 3,000 dishes (idempotent)
alembic upgrade head
python -m scripts.seed

# Start FastAPI + /mcp server
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify health: `GET http://127.0.0.1:8000/health` → `{"status": "ok", "db": "connected"}`.

### 3. Frontend (Genie Web App)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`. You can sign up, log in, or click **Launch Fresh Demo Session** on `/login` to create an isolated eval profile immediately.

---

## Getting a Test Bearer Token

### Option A: Automated Eval Endpoint (`POST /api/eval/token`)
Creates a fresh isolated user mapped to the city's default coordinates and returns a Bearer token usable for both REST and `/mcp`:

```bash
curl -s -X POST http://127.0.0.1:8000/api/eval/token \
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

Supported `diet` values: `"veg"`, `"jain"`, `"eggetarian"`, `"nonveg"`.
Supported cities: `"Bengaluru"`, `"Mumbai"`, `"Delhi"`, `"Hyderabad"`, `"Chennai"`, `"Pune"`.

### Option B: Account UI
Log in to the web app, navigate to **Profile & MCP** (`/profile`), and generate or revoke personal MCP Bearer tokens.

---

## Connecting External MCP Clients (`/mcp`)

The Twiggy MCP server exposes 8 typed tools over **Streamable HTTP** at `<BACKEND_URL>/mcp`:
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

### 1. MCP Inspector (CLI & Web UI)
CLI verification (Streamable HTTP):
```bash
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \
  --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" \
  --method tools/list
```

Call a tool:
```bash
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \
  --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" \
  --method tools/call \
  --tool-name search_restaurants \
  --tool-arg max_eta_minutes=30 \
  --tool-arg max_dish_price=300
```

Web UI:
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, set URL to `http://127.0.0.1:8000/mcp` (or your deployed URL), add header `Authorization: Bearer YOUR_TOKEN`, and click **Connect**.

### 2. Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json`)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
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
        "http://127.0.0.1:8000/mcp",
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

# Frontend TypeScript & production build check
cd frontend
npm run build
```

---

## End-to-End Evaluation Results (M6)

Run all 40 intents from `data/intents.json` end to end (each with a fresh isolated user via `POST /api/eval/token`, judged strictly from database state — `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items` — never from model self-reports):

```bash
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0
```

Raw per-intent results are saved verbatim in [evals/results.json](evals/results.json).

### Summary Metrics (`gemini-2.5-flash` via `/mcp`)

| Run | Intents | Task Success | Constraint Violations | Avg Tool Calls | Mean Latency | p50 Latency | Total Cost (USD) | Avg Cost / Intent |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline (Run 1)** | 40 | **31 / 40 (77.5%)** | **0** | 4.25 | 18,220.9 ms | 15,443.7 ms | \$0.113648 | \$0.002841 |
| **Post-Fix (Run 2)** | 40 | **38 / 40 (95.0%)** | **0** | 4.12 | 17,960.9 ms | 17,489.5 ms | \$0.118130 | \$0.002953 |

### Real Failure Analysis, Root Causes & Fixes

1. **Failure Fixed — Re-calling `preview_order` on the `"yes"` confirmation turn (Intents #7, #21, #27, #35)**:
   - **Symptom**: On Turn 1, Genie searched, added a valid safe dish to cart, called `preview_order`, and asked *"Would you like me to place this order?"*. On Turn 2, when the user replied `"yes"`, 0 orders were placed in the DB (`previewed_but_failed_to_place_on_yes`).
   - **Root Cause**: Turn 2 history only replayed user/assistant text messages (omitting Turn 1's raw tool trace), and the system prompt noted the pending `confirmation_id` without telling the model not to re-run `preview_order`. Gemini therefore called `preview_order` again on Turn 2 before calling `place_order`, triggering our server-side same-turn confirmation gate (`if preview_called_this_turn: block place_order`).
   - **Fix**: Updated `_build_system_prompt` in [backend/app/agent/genie.py](backend/app/agent/genie.py) so when `pending_confirmation_step` is `1` or `2`, Genie receives explicit instructions to invoke `place_order(confirmation_id="...")` directly on confirmation without re-previewing an unchanged cart — keeping the code-level confirmation gate 100% intact. All 4 intents (#7, #21, #27, #35) immediately passed in Run 2.
2. **Failure Fixed — Free-tier HTTP 429 exhaustion & API key in URL logs (Intents #12, #18, #36, #40)**:
   - **Symptom**: 4 intents failed with Gemini `429 Too Many Requests` after 4 short retries, and `httpx` logged the `?key=` query string on errors.
   - **Fix**: Switched `GeminiProvider` in [backend/app/agent/llm.py](backend/app/agent/llm.py) to pass the key via the `x-goog-api-key` header (zero key leakage in logs) and increased exponential backoff to 6 attempts (honoring `Retry-After`). All 4 intents passed in Run 2.
3. **Remaining Honest Failures (2 / 40 — Intents #5 and #20)**:
   - **Intent #5** (*Pune, `"order 10 paneer biryanis for the office"`*): The seeded dataset has 0 Biryani restaurants / 0 Paneer Biryani dishes in Pune.
   - **Intent #20** (*Mumbai, `"a dessert under 150"`*): The seeded dataset has 0 open `Desserts` restaurants in Mumbai.
   - **Cause**: In both cases, Gemini spent all `MAX_TOOL_ITERATIONS = 10` retrying `search_restaurants` / `get_menu` across different queries looking for an item that does not exist in that city, hitting the loop cap and returning the generic fallback message instead of summarizing unavailability. Notably, **0 constraint violations** occurred in either case (no hallucinated dishes, no closed restaurants, no allergen/diet/budget leaks).
