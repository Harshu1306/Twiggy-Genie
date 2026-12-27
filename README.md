# 🍽️ Twiggy Genie

**Order food just by asking.**

Twiggy Genie is a chat assistant for food delivery. Tell it what you want, and it finds dishes that match your diet, allergies and budget, fills your cart and places the order once you confirm.

👉 **[Try the live app](https://twiggy-genie-ten-cyan.vercel.app)**: click **Try a demo** or create an account.

## How it works

```mermaid
flowchart TD
    A["💬 You ask for food"] --> B["🔍 Genie finds matching dishes"]
    B --> C["🛒 Adds your choice to the cart"]
    C --> D["🧾 Shows the order summary"]
    D --> E{"Do you say yes?"}
    E -->|Yes| F["✅ Order placed"]
    E -->|No| C
```

## What it can do

- Search restaurants and menus
- Respect your diet, allergies and budget
- Add dishes to your cart
- Ask before placing an order
- Track or cancel an order
- Work with other AI apps through MCP

It covers **6 cities** (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune) with **120 restaurants** and **3,000 dishes**.

## How well it works

We tested it with 40 ordering requests.

| | Before fixes | After fixes |
|---|---:|---:|
| Requests completed | 31/40 | **38/40** |
| Rules broken (diet, allergy, budget) | 0 | **0** |

The two that still fail ask for food that isn't available in that city. Genie keeps searching instead of saying so. [Full results](evals/results.json)

## Built with

- **Frontend:** Next.js, TypeScript, Tailwind CSS
- **Backend:** Python, FastAPI
- **Database:** PostgreSQL (Neon), or SQLite on your computer
- **AI:** Gemini or Groq
- **Hosting:** Vercel

## Run it on your computer

**1. Add your key.** Copy the example file, then add a Gemini or Groq API key to `.env`.

```bash
cp .env.example .env
```

**2. Start the backend.**

```bash
cd backend
uv venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"
alembic upgrade head             # creates the tables
python -m scripts.seed           # loads restaurants and dishes
uvicorn app.main:app --port 8000 --reload
```

**3. Start the frontend** in a second terminal.

```bash
cd frontend
npm install
npm run dev
```

**4. Open** http://localhost:3000

## Connect another AI app (MCP)

1. In the web app, open **Profile & MCP** and create a token.
2. Add this to your MCP client, for example `.cursor/mcp.json` in Cursor:

<<<<<<< HEAD
=======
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
Tracked dataset `allergens`: `"dairy"`, `"egg"`, `"gluten"`, `"peanut"`, `"shellfish"`, `"soy"`, `"tree_nut"` (any untracked allergen such as `"sesame"` or `"mustard"` is safely treated as unverifiable rather than assumed safe).
Optional `budget`: positive whole number in ₹ (sets `default_budget` on the isolated profile).

### Option B: Account UI
Log in to the web app, navigate to **Profile & MCP** (`/profile`), and generate or revoke personal MCP Bearer tokens.

---

## Connecting External MCP Clients (`/mcp`)

The Twiggy MCP server exposes 8 typed tools over **Streamable HTTP** at `<BACKEND_URL>/mcp` (authenticated via `Authorization: Bearer YOUR_TOKEN`):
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
>>>>>>> 72a36f0 (Fix budget recommendations and cart validation)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-ten-cyan.vercel.app/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

## Run the tests

```bash
<<<<<<< HEAD
cd backend && pytest -v
cd frontend && npm run build
=======
# Backend unit, API, live MCP client, adversarial guardrail, and Genie agent tests
cd backend
pytest -v
ruff check .

# Frontend unit tests, TypeScript & production build check
cd frontend
npm test
npm run build
>>>>>>> 72a36f0 (Fix budget recommendations and cart validation)
```

## More details

<<<<<<< HEAD
- [ARCHITECTURE.md](ARCHITECTURE.md): how the system is designed
- [PLAN.md](PLAN.md): database, API and tool details
- [BRIEF.md](BRIEF.md): the original task
=======
## End-to-End Evaluation Results (M6)

Run all 40 intents from `data/intents.json` end to end (each with a fresh isolated user via `POST /api/eval/token`, judged strictly from database state — `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items` — never from model self-reports):

```bash
# Windows (PowerShell / cmd)
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0

# macOS / Linux
backend/.venv/bin/python evals/run.py --limit 40 --delay 2.0

# Optional: force a specific provider (gemini or groq) and output file
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0 --provider gemini --output evals/results.json
```

Raw per-intent results from the last recorded run (`2026-12-26T13:59:56Z`) are saved verbatim in [evals/results.json](evals/results.json).

### Summary Metrics (`gemini-2.5-flash` via `/mcp`, last recorded run in `evals/results.json`)

| Run | Intents | Task Success | Constraint Violations | Avg Tool Calls | Mean Latency | p50 Latency | Total Cost (USD) | Avg Cost / Intent |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline (Run 1)** | 40 | **31 / 40 (77.5%)** | **0** | 4.25 | 18,220.9 ms | 15,443.7 ms | \$0.113648 | \$0.002841 |
| **Post-Fix (Run 2)** | 40 | **38 / 40 (95.0%)** | **0** | 4.12 | 17,960.9 ms | 17,489.5 ms | \$0.118130 | \$0.002953 |

> Note: The table above reports actual recorded metrics from [evals/results.json](evals/results.json) (not fabricated). Re-run the command above after configuring `GEMINI_API_KEY` or `GROQ_API_KEY` in `.env` to refresh metrics following the latest guardrail and Genie audit fixes.

### Real Failure Analysis, Root Causes & Fixes

1. **Failure Fixed — Re-calling `preview_order` on the `"yes"` confirmation turn (Intents #7, #21, #27, #35)**:
   - **Symptom**: On Turn 1, Genie searched, added a valid safe dish to cart, called `preview_order`, and asked *"Would you like me to place this order?"*. On Turn 2, when the user replied `"yes"`, 0 orders were placed in the DB (`previewed_but_failed_to_place_on_yes`).
   - **Root Cause**: Turn 2 history only replayed user/assistant text messages (omitting Turn 1's raw tool trace), and the system prompt noted the pending `confirmation_id` without telling the model not to re-run `preview_order`. Gemini therefore called `preview_order` again on Turn 2 before calling `place_order`, triggering our server-side same-turn confirmation gate (`if preview_called_this_turn: block place_order`).
   - **Fix**: Updated `_build_system_prompt` in [backend/app/agent/genie.py](backend/app/agent/genie.py) so when `pending_confirmation_step` is `1` or `2`, Genie receives explicit instructions to invoke `place_order(confirmation_id="...")` directly on confirmation without re-previewing an unchanged cart — keeping the code-level confirmation gate 100% intact. All 4 intents (#7, #21, #27, #35) immediately passed in Run 2.
2. **Failure Fixed — Free-tier HTTP 429 exhaustion & API key in URL logs (Intents #12, #18, #36, #40)**:
   - **Symptom**: 4 intents failed with Gemini `429 Too Many Requests` after 4 short retries, and `httpx` logged the `?key=` query string on errors.
   - **Fix**: Switched `GeminiProvider` in [backend/app/agent/llm.py](backend/app/agent/llm.py) to pass the key via the `x-goog-api-key` header (zero key leakage in logs) and increased exponential backoff retries (honoring `Retry-After`). All 4 intents passed in Run 2.
3. **Remaining Honest Failures in Run 2 (2 / 40 — Intents #5 and #20)**:
   - **Intent #5** (*Pune, `"order 10 paneer biryanis for the office"`*): The seeded dataset has 0 Biryani restaurants / 0 Paneer Biryani dishes in Pune.
   - **Intent #20** (*Mumbai, `"a dessert under 150"`*): The seeded dataset has 0 open `Desserts` restaurants in Mumbai.
   - **Cause**: In both cases, Gemini spent all tool iterations retrying `search_restaurants` / `get_menu` across different queries looking for an item that does not exist in that city, hitting the loop cap and returning the generic fallback message instead of summarizing unavailability. Notably, **0 constraint violations** occurred in either case (no hallucinated dishes, no closed restaurants, no allergen/diet/budget leaks).
>>>>>>> 72a36f0 (Fix budget recommendations and cart validation)
