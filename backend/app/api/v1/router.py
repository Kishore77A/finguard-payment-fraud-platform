from fastapi import APIRouter

from app.api.v1 import accounts, admin, auth, fraud, health, ledger, payments, reviews, settlement

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(accounts.router)
api_router.include_router(payments.router)
api_router.include_router(settlement.router)
api_router.include_router(ledger.router)
api_router.include_router(fraud.router)
api_router.include_router(reviews.router)
api_router.include_router(admin.router)
