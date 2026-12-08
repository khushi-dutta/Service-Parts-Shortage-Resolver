# Popcorn | Start Here

## Submission Links

- **GitHub Repository:** https://github.com/khushi-dutta/Service-Parts-Shortage-Resolver
- **Live Deployed Prototype:** https://service-parts-shortage-resolver.vercel.app/

## Steps to Start the App Locally

**Prerequisites:** Python 3.12 or 3.13, and Node.js 18+ (for building the frontend).

### 1. Backend & Frontend Setup

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
```

**macOS / Linux:**
```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd frontend && npm ci && npm run build && cd ..
```

### 2. Run the Application

**Windows (PowerShell):**
```powershell
$env:MANAGER_PIN = "popcorn-demo-2026"
$env:ADVISOR_PIN = "advisor-demo-2026"
.\.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

**macOS / Linux:**
```bash
export MANAGER_PIN="popcorn-demo-2026"
export ADVISOR_PIN="advisor-demo-2026"
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

Open **http://127.0.0.1:8001** in your browser (or click **Launch Judge Demo** on the sign-in screen).
