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
cd backend && pytest -v
cd frontend && npm run build
```

## More details

- [ARCHITECTURE.md](ARCHITECTURE.md): how the system is designed
- [PLAN.md](PLAN.md): database, API and tool details
- [BRIEF.md](BRIEF.md): the original task
