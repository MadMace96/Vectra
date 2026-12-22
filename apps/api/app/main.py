import os
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import initialize_database
from app.market import router as market_router
from app.cardbase import router as cardbase_router

app = FastAPI(
    title="Vectra API",
    version="0.2.0",
    description="Market intelligence for collectibles, beginning with Magic: The Gathering.",
)

origins = [origin.strip() for origin in os.getenv("VECTRA_WEB_ORIGIN", "http://localhost:3000").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-Vectra-Token"],
)

app.include_router(market_router)
app.include_router(cardbase_router)


@app.on_event("startup")
def startup() -> None:
    initialize_database()


@app.get("/health", tags=["operations"])
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "vectra-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/v1", tags=["meta"])
async def api_root() -> dict[str, str]:
    return {
        "name": "Vectra",
        "version": "0.2.0",
        "market": "Magic: The Gathering",
        "status": "market-history",
    }
