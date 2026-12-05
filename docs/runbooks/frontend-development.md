# Frontend Development Runbook

## 1. Prerequisites

- Node.js 24+ and npm 11+
- Running NEXUS FastAPI backend on `http://127.0.0.1:8000` (with `CORS_ORIGINS` allowing `http://127.0.0.1:3001` and `http://localhost:3001`)

> Note: Port `3000` is intentionally avoided in local development; NEXUS Web runs on port **`3001`**.

## 2. Install & Run Development Server

```powershell
Set-Location apps/web
npm install
npm run dev
```

Open `http://127.0.0.1:3001` in your browser.

## 3. Verification Commands

```powershell
Set-Location apps/web
npm run typecheck
npm run test
npm run build
```

## 4. Live End-to-End Playwright Test

With the NEXUS backend (`127.0.0.1:8000`), Docker telemetry stack, and NEXUS frontend (`127.0.0.1:3001`) running:

```powershell
Set-Location apps/web
npm run test:e2e
```

