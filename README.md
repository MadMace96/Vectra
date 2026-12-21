# Vectra

**Don't just show what moved. Explain why it moved, identify what might move next, and prove whether the prediction was right.**

Vectra is a market-intelligence platform for collectibles. The first market is Magic: The Gathering (MTG). The product is designed to explain market movement, surface evidence-backed catalysts, track forecasts, and measure prediction accuracy over time.

## Product principles

- Research and decision support only. Vectra does not execute trades.
- Separate observed facts from hypotheses and model-generated explanations.
- Preserve source, retrieval time, event time, and forecast information cutoff.
- Prevent future-data leakage in historical analysis and backtests.
- Treat liquidity and volume as important context, not optional decoration.
- Track forecast outcomes, including misses, rather than only highlighting wins.

## Initial architecture

A **modular monolith** with a responsive PWA frontend, a Python API, PostgreSQL, and background jobs. Keep clear module boundaries without introducing microservices prematurely.

- `apps/web` — Next.js PWA interface
- `apps/api` — FastAPI application and domain modules
- `docs` — architecture and product decisions
- PostgreSQL — persistent application and market data

## Local development

### API

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API health endpoint is `http://localhost:8000/health`.

### Web

```bash
cd apps/web
npm install
npm run dev
```

The web app runs at `http://localhost:3000`.

## Current status

This repository contains the initial application foundation and architecture notes. It does not yet include live market-data integrations, authentication, production deployment, or validated forecasting models. No market data or forecasts should be treated as live until those capabilities are implemented and tested.

## Security

Never commit credentials, API keys, private user data, or production secrets. Use environment variables and deployment-provider secret storage.
