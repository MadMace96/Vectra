import os
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import initialize_database
from app.market import router as market_router
from app.cardbase import router as cardbase_router
from app.competitive import router as competitive_router
from app.card_intelligence import router as card_intelligence_router
from app.market_drivers import router as market_drivers_router
from app.youtube_signals import router as youtube_signals_router
from app.x_signals import router as x_signals_router
from app.evidence_coverage import router as evidence_coverage_router
from app.portfolio import router as portfolio_router
from app.research_candidates import router as research_candidates_router


origins = [origin.strip() for origin in os.getenv("VECTRA_WEB_ORIGIN", "http://localhost:3000").split(",") if origin.strip()]
app = FastAPI(
    title="Vectra Optima API",
    version="0.2.0",
    description="Market intelligence for collectibles, beginning with Magic: The Gathering.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-Vectra-Token"],
)

app.include_router(market_router)
app.include_router(cardbase_router)
app.include_router(competitive_router)
app.include_router(card_intelligence_router)
app.include_router(market_drivers_router)
app.include_router(youtube_signals_router)
app.include_router(x_signals_router)
app.include_router(evidence_coverage_router)
app.include_router(portfolio_router)
app.include_router(research_candidates_router)


@app.on_event("startup")
async def startup() -> None:
    # Scheduled daily price collection is owned by GitHub Actions. Keeping
    # ingestion out of API processes prevents duplicate runs across replicas.
    # The Cardbase checkpoint watchdog remains independently registered by
    # its router and is intentionally not disabled here.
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
        "name": "Vectra Optima",
        "version": "0.2.0",
        "market": "Magic: The Gathering",
        "status": "speculation-portfolio-and-market-intelligence",
    }
