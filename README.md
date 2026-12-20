# FinGuard

Simulated payment processing and fraud detection platform. Work in progress.

## Quick start
1. `copy .env.example .env`
2. `docker compose up -d`
3. `cd backend && pip install -r requirements.txt`
4. `alembic upgrade head`
5. `uvicorn app.main:app --reload`
