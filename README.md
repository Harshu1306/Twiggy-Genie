# 🍽️ Twiggy Genie

### Your AI-Powered Conversational Food Ordering Assistant

Twiggy Genie is an intelligent food ordering application that transforms traditional food ordering into a simple, interactive conversation.

Powered by Large Language Models (LLMs) and Model Context Protocol (MCP), Genie helps users discover restaurants, explore menus, manage carts, place orders, and track deliveries using natural language.

Instead of browsing hundreds of dishes, simply tell Genie what you want!

> “Find me a vegetarian dinner under ₹300 in Hyderabad.”

## 🚀 Live Demo

**[Launch Twiggy Genie](https://twiggy-genie-ten-cyan.vercel.app)**

Click **Launch Fresh Demo Session** or create an account to get started.

## 🎯 Problem Statement

Traditional food ordering applications require users to manually browse restaurants, compare prices, check ingredients, and navigate multiple screens.

This becomes particularly challenging for users with dietary restrictions, food allergies, limited budgets, and specific food preferences.

Twiggy Genie solves this problem by providing a conversational food ordering experience with intelligent recommendations and backend-enforced safety rules.

## ✨ Key Features

- **AI-Powered Conversation:** Discover and order food using natural language.
- **Speech-to-Text:** Speak your food requests instead of typing.
- **Personalized Recommendations:** Get suggestions based on cuisine, budget, dietary preferences, spice level, ratings, and delivery time.
- **Smart Cart Management:** Add, update, remove, and view cart items through conversation.
- **Budget Protection:** Prevent orders from exceeding specified spending limits.
- **Dietary and Allergen Protection:** Filter incompatible and unverified food items.
- **Secure Order Confirmation:** Place orders only after explicit user approval.
- **Live Order Tracking:** Track the simulated delivery journey.
- **Preference Memory:** Remember user preferences and support requests such as “my usual.”
- **Live Tool-Call Trace:** View the backend tools used by Genie.
- **MCP Integration:** Enable structured communication between AI models and backend services.

## 📊 Dataset Coverage

| Category | Coverage |
|---|---|
| Cities | 6 |
| Restaurants | 120 |
| Dishes | 3,000 |
| MCP Tools | 8 |
| Dietary Preferences | 4 |

**Supported Cities:** Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune.

**Dietary Preferences:** Vegetarian, Non-Vegetarian, Jain, and Eggetarian.

## ⚙️ How It Works

1. The user enters a food request through text or voice.
2. The AI model understands the user's intent and preferences.
3. MCP connects the AI model with the appropriate backend tools.
4. The backend retrieves relevant information from the database.
5. Genie recommends dishes that satisfy the user's requirements.
6. The user adds preferred dishes to the cart.
7. The backend validates the cart and generates an order preview.
8. The order is placed after explicit user confirmation.
9. The user can track the order through its delivery lifecycle.

## 🏗️ System Architecture

**User (Text / Voice)**

↓

**Next.js Chat Interface**

↓

**AI Agent (LLM)**

↓

**Model Context Protocol (MCP)**

↓

**FastAPI Commerce Service**

↓

**Database (PostgreSQL / SQLite)**

The backend retrieves and validates information before returning results to the AI agent, which presents them to the user in a conversational format.

## 🔌 Model Context Protocol (MCP)

Model Context Protocol is a standardized protocol that enables AI models to interact with external tools, applications, and data sources.

In Twiggy Genie, MCP acts as a bridge between the AI agent and the food ordering backend.

Instead of generating imaginary restaurant details or order information, Genie uses MCP tools to retrieve database-backed information and perform supported operations.

### Available MCP Tools

| Tool | Description |
|---|---|
| `search_restaurants` | Search restaurants and dishes based on user preferences. |
| `get_menu` | Retrieve menu items, prices, and food details. |
| `add_to_cart` | Add, update, or remove cart items. |
| `view_cart` | Display cart items, total price, and delivery estimate. |
| `preview_order` | Validate the cart and generate a confirmation ID. |
| `place_order` | Place an order after user confirmation. |
| `track_order` | Retrieve the current order status. |
| `cancel_order` | Cancel an eligible order. |

## 🛡️ Safety and Guardrails

Twiggy Genie implements server-side validation to ensure that critical operations do not depend solely on AI-generated responses.

| Guardrail | Functionality |
|---|---|
| Dietary Protection | Blocks food incompatible with user preferences. |
| Allergen Protection | Blocks unsafe or unverified food items. |
| Budget Validation | Prevents unauthorized budget violations. |
| Location Validation | Prevents cross-city orders. |
| Restaurant Availability | Prevents orders from closed restaurants. |
| Cart Validation | Restricts each cart to a single restaurant. |
| Order Confirmation | Requires a valid, single-use confirmation ID. |
| High-Value Orders | Requires additional confirmation above ₹2,000. |
| Prompt Injection Protection | Enforces backend rules even when users request bypasses. |

## 📦 Order Lifecycle

`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`

Users can also cancel orders when cancellation is permitted.

Live order updates are delivered using Server-Sent Events (SSE).

## 💻 Technology Stack

| Component | Technology |
|---|---|
| Frontend | Next.js 15, TypeScript, Tailwind CSS |
| Backend | Python, FastAPI |
| AI Models | GPT-OSS-120B, GPT-OSS-20B, Gemini 2.5 Flash |
| LLM Providers | Groq, Google Gemini |
| Tool Integration | Model Context Protocol (MCP) |
| Database | PostgreSQL (Neon), SQLite |
| ORM | SQLAlchemy |
| Database Migrations | Alembic |
| Voice Input | Speech-to-Text |
| Real-Time Updates | Server-Sent Events (SSE) |
| Deployment | Vercel |
| Testing | Pytest, Ruff, Frontend Tests |

## 📁 Project Structure

```text
Twiggy-Genie/
├── backend/          # Backend, AI agent and MCP server
├── frontend/         # User interface
├── data/             # Food dataset and evaluation intents
├── evals/            # Evaluation scripts and results
├── .env.example      # Environment configuration template
├── vercel.json       # Deployment configuration
├── render.yaml       # Alternative deployment configuration
├── ARCHITECTURE.md   # System architecture
├── PLAN.md           # Implementation plan
├── BRIEF.md          # Project requirements
└── README.md         # Project documentation
```

## 🛠️ Installation and Local Setup

### Prerequisites

- Python 3.11 or later
- Node.js and npm
- Git
- uv package manager
- Groq or Gemini API key

### 1. Clone the Repository

```bash
git clone https://github.com/Harshu1306/Twiggy-Genie.git
cd Twiggy-Genie
```

### 2. Configure Environment Variables

Create a `.env` file from the provided template.

```powershell
Copy-Item .env.example .env
```

Configure the Groq API key:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
```

Alternatively, use Gemini:

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_api_key
```

Never commit API keys or the `.env` file to GitHub.

### 3. Start the Backend

```powershell
cd backend
uv venv .venv
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 4. Start the Frontend

Open a new terminal from the project root.

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

## 💬 Example Conversations

| User Request | Genie's Action |
|---|---|
| Find vegetarian food under ₹250. | Recommends matching dishes within budget. |
| Suggest spicy biryani. | Searches for dishes matching spice preferences. |
| I have a peanut allergy. | Filters unsafe and unverified dishes. |
| Show me Jain food options. | Retrieves compatible food items. |
| Add two of these to my cart. | Updates the cart. |
| Show my cart. | Displays selected items and total price. |
| Place my order. | Generates an order preview and requests confirmation. |
| Track my order. | Displays the current delivery status. |

## 📈 Performance and Evaluation

Twiggy Genie was evaluated using 40 user intents covering food discovery, cart management, order placement, and constraint handling.

| Metric | Initial Results | Improved Results |
|---|---:|---:|
| Successful Tasks | 23/40 | 38/40 |
| Task Success Rate | 57.5% | 95% |
| Constraint Violations | 0 | 0 |
| Average Response Latency | 10.19s | 10.12s |
| Average Cost per Intent | $0.000592 | $0.001292 |

### Key Achievements

- Achieved a **95% task success rate**.
- Improved task success by **37.5 percentage points**.
- Recorded **zero constraint violations** across both evaluation runs.
- Maintained low API costs per user intent.
- Improved reliability through LLM fallback and order confirmation handling.

These results represent recorded evaluation runs and have not been remeasured following the Speech-to-Text update.

## 🧪 Testing

### Backend Testing

```bash
pytest -v
ruff check .
```

### Frontend Testing

```bash
npm test
npm run build
```

### Intent Evaluation

Run from the project root:

```powershell
backend/.venv/Scripts/python.exe evals/run.py --limit 40 --delay 2.0
```

## 🔮 Future Enhancements

- Multilingual voice input.
- Real restaurant and delivery service integration.
- Secure online payment integration.
- Expanded restaurant and food datasets.
- Advanced personalized recommendations.
- Improved conversational intelligence.

## 📝 Project Scope

Twiggy Genie demonstrates how AI agents and MCP can simplify food commerce through natural language interactions, structured tool execution, and reliable backend validation.

The application currently uses a seeded food dataset and a simulated delivery lifecycle. Real restaurant fulfillment and payment processing are not integrated.

---

**Twiggy Genie — From craving to ordering, just a conversation away.**
