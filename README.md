# Twiggy Genie

An AI-powered food-ordering assistant built with **FastAPI**, **FastMCP**, **Google ADK (`gemini-3.5-flash-lite`)**, **SQLAlchemy 2.0**.

For system design, ER diagram, data model, and engineering trade-offs, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 1. Setup

### Local Development (PowerShell)

```powershell
# 1. Install dependencies into the virtual environment
pip.exe install -r requirements.txt

# 2. Copy the environment template and configure secrets
copy .env.example .env
# Edit .env and set GEMINI_API_KEY, DATABASE_URL, BASE_URL and a strong JWT_SECRET 
# To run it locally use http://127.0.0.1:8000 as BASE_URL and sqlite:///./twiggy_genie.db as DATABASE_URL

# 3. Seed the catalog
python.exe -m src.db.seed

# 4. Run the automated test suite
python.exe -m pytest -v

# 5. Start the server (REST API + /mcp + Web UI)
python.exe -m uvicorn src.main:app --reload
```

### Local Endpoints

| Service | URL |
| :--- | :--- |
| Web UI | `http://127.0.0.1:8000` |
| Swagger API Docs | `http://127.0.0.1:8000/docs` |
| Health Check | `http://127.0.0.1:8000/health` |
| FastMCP (Streamable HTTP) | `http://127.0.0.1:8000/mcp` |

### Running Evaluations (`evals/run_evals.py`)

With the server running and `GEMINI_API_KEY` set in `.env`:

```powershell
python.exe -m evals.run_evals --limit 25 --base-url http://127.0.0.1:8000
```

Output is saved to `evals/results.json`.

### MCP Client Configuration

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <EVAL_OR_USER_JWT>"
      }
    }
  }
}
```

---

## 2. `.env.example`

```env
# Environment: development | production
APP_ENV=development
BASE_URL=http://127.0.0.1:8000

# Database
# Production (Supabase PostgreSQL Pooler):
# DATABASE_URL=postgresql://USER:PASSWORD@HOST:6543/postgres?sslmode=require
# Local dev / tests fallback (leave unset or use SQLite):
DATABASE_URL=sqlite:///./twiggy_genie.db

# JWT Auth (HS256) — use a random 32+ character string in production
JWT_SECRET=replace-with-a-strong-random-secret-at-least-32-chars
JWT_ISSUER=twiggy-genie
JWT_AUDIENCE=twiggy-genie-api
JWT_EXPIRE_MINUTES=1440

# Google Gemini API key (for Genie ADK agent)
GEMINI_API_KEY=your-gemini-api-key-here
```

| Variable | Purpose | Default / Notes |
| :--- | :--- | :--- |
| `APP_ENV` | Controls `debug` mode and `Secure` cookie flag | `development` (`production` enables `Secure` cookies) |
| `BASE_URL` | Base URL used by the ADK agent to connect to `/mcp` | `http://127.0.0.1:8000` |
| `DATABASE_URL` | SQLAlchemy DB URL (`postgres://` / `postgresql://` auto-normalized to `postgresql+psycopg://`) | `sqlite:///./twiggy_genie.db` |
| `JWT_SECRET` | HS256 signing secret shared by FastAPI and FastMCP `JWTVerifier` | Must be overridden with a 32+ char random secret in prod |
| `JWT_ISSUER` | Expected JWT `iss` claim | `twiggy-genie` |
| `JWT_AUDIENCE` | Expected JWT `aud` claim | `twiggy-genie-api` |
| `JWT_EXPIRE_MINUTES` | Token and cookie lifetime in minutes | `1440` (24 hours) |
| `GEMINI_API_KEY` | API key for Google ADK / Gemini Flash (`GOOGLE_API_KEY` fallback supported) | Required for live `POST /api/chat` and `evals/run_evals.py` |

---

## 3. Test Logins

`src/db/seed.py` seeds **only** the restaurant and dish catalog (`R001`–`R120`, `D0001`–`D3000`). **No default user credentials are pre-seeded** in the database. Use either authentication flow below to test:

### Option A — Create a Web User Account (Flow A: HTTP-only Cookie)

Sign up directly in the Web UI (`http://127.0.0.1:8000`) or via `POST /api/auth/signup`:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/signup \
  -H "Content-Type: application/json" \
  -d '{
    "email": "demo@example.com",
    "password": "DemoPassword123!",
    "full_name": "Demo User",
    "city": "Bengaluru",
    "address": "Indiranagar, Bengaluru",
    "diet": "veg",
    "allergens": ["peanut"],
    "budget": 500
  }'
```

Subsequent logins use `POST /api/auth/login` with `email` and `password`.

### Option B — Fresh Isolated Evaluator Token (Flow B: Bearer JWT)

No email/password needed. Creates an isolated `is_eval=True` user and returns a signed HS256 JWT valid for both `/api/*` and `/mcp`:

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Response:

```json
{ "token": "<HS256_JWT>" }
```

Use as `Authorization: Bearer <token>`.

---
