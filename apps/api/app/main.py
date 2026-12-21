from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="Vectra API",
    version="0.1.0",
    description="Market intelligence for collectibles, beginning with Magic: The Gathering.",
)

# Local development defaults. Replace with an explicit allowlist before production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
        "version": "0.1.0",
        "market": "Magic: The Gathering",
        "status": "foundation",
    }
