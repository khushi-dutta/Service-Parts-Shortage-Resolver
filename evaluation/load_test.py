"""Local scalability, contention, isolation, and real OS process restart checks.

Measures ONLY what genuinely runs locally on SQLite single-process FastAPI + LangGraph SqliteSaver:
  1. CP-SAT scheduling runtime as dealership bays grow (20, 50, 100 bays).
  2. Real 10-thread inventory lock contention (10 threads racing for 1 remaining unit -> 1 winner, 9 blocked).
  3. Concurrent HTTP recovery requests against the FastAPI ASGI app, verifying actual reservation/DB bounds.
  4. Real OS process restart recovery via uvicorn subprocess terminate + fresh subprocess spawn.
  5. Multi-tenant server-account isolation check (TENANT-DEMO vs TENANT-WEST).

Explicit limitations:
  - In-memory EventBus broadcasts within a single process only; multi-worker SSE requires external pub/sub (e.g. Redis).
  - SQLite is the tested database engine; PostgreSQL requires separately installing psycopg.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter, sleep
from typing import Any, Dict, List
import uuid

import httpx

os.environ.setdefault("MANAGER_PIN", "4090")
os.environ.setdefault("ALT_TENANT_MANAGER_PIN", "west-4090")
os.environ.setdefault("AUTH_SECRET_KEY", "local-load-test-secret-key-at-least-32-chars")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.database import PartInventory, SessionLocal, default_ttl_expiry, init_db  # noqa: E402
from app.db_locking import begin_atomic_tx, lock_inventory_row  # noqa: E402
from app.main import app  # noqa: E402
from app.security import issue_manager_token, rate_limiter  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.solver import JobCandidate, SpilloverBayOption, solve_bay_schedule, warmup_solver  # noqa: E402
from app.database import InventoryLock  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _measure_bay_scaling() -> List[Dict[str, Any]]:
    warmup_solver()
    stalled = JobCandidate("SCALE-RO", "2024 Audi Q7", "BRAKES", 120, False, "STANDARD", True, 165.0)
    ready = [
        JobCandidate(f"READY-{i}", "Ready Vehicle", "BRAKES", 25 + (i % 3) * 10, True, "STANDARD", True, 165.0)
        for i in range(6)
    ]
    rows: List[Dict[str, Any]] = []
    for bay_count in (20, 50, 100):
        spill = [
            SpilloverBayOption(
                bay_id=f"BAY-{i:03d}",
                bay_label=f"Bay {i:03d}",
                tech_name=f"Tech {i}",
                tech_certs=["BRAKES", "DIAGNOSTICS"] if i % 4 == 0 else ["DIAGNOSTICS"],
                slack_minutes=220,
                lift_type="Heavy Two-Post Lift",
            )
            for i in range(1, bay_count)
        ]
        timings: List[float] = []
        feasible_count = 0
        for _ in range(10):
            t0 = perf_counter()
            out = solve_bay_schedule(
                stalled_ro=stalled,
                backfill_jobs=ready,
                bay_label="Bay 000",
                bay_tech_certs=["BRAKES", "DIAGNOSTICS"],
                part_eta_minutes=60,
                courier_cost_usd=25.0,
                primary_bay_blocked=True,
                primary_bay_id="BAY-000",
                spillover_bays=spill,
                promised_completion_minutes=240,
            )
            timings.append((perf_counter() - t0) * 1000)
            if out.feasible:
                feasible_count += 1
        s_timings = sorted(timings)
        p95 = s_timings[min(len(s_timings) - 1, int(0.95 * len(s_timings)))]
        rows.append(
            {
                "bays": bay_count,
                "runs": 10,
                "feasible_runs": feasible_count,
                "median_ms": round(median(s_timings), 2),
                "p95_ms": round(p95, 2),
            }
        )
    return rows


def _measure_10_thread_contention() -> Dict[str, Any]:
    init_db()
    with SessionLocal() as db:
        seed_database(db, reset=True)
        inv = db.query(PartInventory).filter_by(store_id="STORE-03", part_id="BC-902").first()
        inv.live_qty = 1
        inv.reserved_qty = 0
        db.commit()

    def _claim(idx: int) -> str:
        with SessionLocal() as tdb:
            try:
                begin_atomic_tx(tdb, advisory_key="STORE-03:BC-902")
                row = lock_inventory_row(tdb, "STORE-03", "BC-902")
                if row and (row.live_qty - row.reserved_qty) >= 1:
                    row.reserved_qty += 1
                    tdb.add(
                        InventoryLock(
                            id=f"RACE10-{idx}-{uuid.uuid4().hex[:4]}",
                            ro_id=f"RO-RACE-{idx}",
                            store_id="STORE-03",
                            part_id="BC-902",
                            qty=1,
                            courier_fee=18.0,
                            eta_minutes=45,
                            status="ACTIVE_HOLD",
                            requires_manager=False,
                            expires_at=default_ttl_expiry(10),
                        )
                    )
                    tdb.commit()
                    return "LOCK_ACQUIRED"
                tdb.rollback()
                return "BLOCKED"
            except Exception:
                tdb.rollback()
                return "CONTENTION_ERROR"

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(_claim, range(10)))

    with SessionLocal() as db:
        row = db.query(PartInventory).filter_by(store_id="STORE-03", part_id="BC-902").first()
        avail = (row.live_qty - row.reserved_qty) if row else -1

    return {
        "threads": 10,
        "winner_count": outcomes.count("LOCK_ACQUIRED"),
        "blocked_count": len(outcomes) - outcomes.count("LOCK_ACQUIRED"),
        "double_booking_prevented": outcomes.count("LOCK_ACQUIRED") == 1,
        "zero_negative_inventory": avail >= 0,
    }


def _measure_concurrent_api_and_tenant_isolation() -> Dict[str, Any]:
    rate_limiter.reset()
    demo_tok = issue_manager_token("4090")["access_token"]
    west_tok = issue_manager_token("west-4090", account_id="west-manager")["access_token"]
    headers = {"Authorization": f"Bearer {demo_tok}"}
    west_headers = {"Authorization": f"Bearer {west_tok}"}

    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)

        def _hit(_idx: int) -> tuple[int, str, str, float]:
            t0 = perf_counter()
            resp = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"}, headers=headers)
            body = resp.json() if resp.status_code == 200 else {}
            return resp.status_code, str(body.get("lock_id") or ""), str(body.get("outcome") or ""), (perf_counter() - t0) * 1000

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_hit, range(10)))

        # Verify tenant isolation with genuinely server-bound alternate tenant token
        west_dash = client.get("/api/dashboard", headers=west_headers).json()
        first_lock = next((r[1] for r in results if r[1]), None)
        cross_lock_status = (
            client.get(f"/api/locks/{first_lock}/provider-status", headers=west_headers).status_code
            if first_lock
            else 404
        )
        cross_resolve_status = client.post(
            "/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"}, headers=west_headers
        ).status_code

    with SessionLocal() as db:
        s3 = db.query(PartInventory).filter_by(store_id="STORE-03", part_id="BC-902").first()
        within_stock_bounds = bool(s3 and s3.reserved_qty <= s3.live_qty and s3.reserved_qty >= 0)

    statuses = [r[0] for r in results]
    lock_ids = {r[1] for r in results if r[1]}
    lats = sorted(r[3] for r in results)
    return {
        "concurrent_http_resolve": {
            "requests": len(results),
            "workers": 6,
            "http_200_count": sum(1 for s in statuses if s == 200),
            "http_5xx_count": sum(1 for s in statuses if s >= 500),
            "distinct_locks_created": len(lock_ids),
            "stock_bounds_preserved": within_stock_bounds,
            "median_ms": round(median(lats), 2),
            "p95_ms": round(lats[min(len(lats) - 1, int(0.95 * len(lats)))], 2),
        },
        "tenant_isolation": {
            "alt_tenant_empty_ro_list": west_dash.get("repair_orders") == [],
            "cross_tenant_lock_status": cross_lock_status,
            "cross_tenant_resolve_status": cross_resolve_status,
            "isolated": west_dash.get("repair_orders") == [] and cross_lock_status == 404 and cross_resolve_status == 404,
        },
    }


def _wait_health(base_url: str, timeout_s: float = 15.0) -> None:
    deadline = perf_counter() + timeout_s
    while perf_counter() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=1.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        sleep(0.15)
    raise RuntimeError(f"Server at {base_url} failed health check within {timeout_s}s")


def _measure_real_process_restart() -> Dict[str, Any]:
    """Start real uvicorn subprocess -> hold >$75 transfer -> kill process -> start fresh process -> approve."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_url = f"sqlite:///{Path(tmpdir) / 'restart_test.db'}"
        ckpt_path = str(Path(tmpdir) / "restart_graph.db")
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        env = {
            **os.environ,
            "DATABASE_URL": db_url,
            "CHECKPOINT_DB_PATH": ckpt_path,
            "MANAGER_PIN": "4090",
            "AUTH_SECRET_KEY": "subprocess-restart-secret-key-at-least-32-chars",
        }

        cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"]
        p1 = subprocess.Popen(cmd, cwd=str(BACKEND_DIR), env=env)
        try:
            _wait_health(base_url)
            tok = httpx.post(f"{base_url}/api/auth/manager-session", json={"pin": "4090"}, timeout=5.0).json()["access_token"]
            hdrs = {"Authorization": f"Bearer {tok}"}
            held = httpx.post(
                f"{base_url}/api/resolve",
                json={"ro_id": "RO #4821", "scenario": "transfer_above_75"},
                headers=hdrs,
                timeout=10.0,
            ).json()
            lock_id = held["lock_id"]
        finally:
            p1.terminate()
            p1.wait(timeout=10)

        p2 = subprocess.Popen(cmd, cwd=str(BACKEND_DIR), env=env)
        try:
            _wait_health(base_url)
            tok2 = httpx.post(f"{base_url}/api/auth/manager-session", json={"pin": "4090"}, timeout=5.0).json()["access_token"]
            hdrs2 = {"Authorization": f"Bearer {tok2}"}
            app_resp = httpx.post(
                f"{base_url}/api/locks/{lock_id}/approve",
                json={},
                headers=hdrs2,
                timeout=10.0,
            )
            approved_ok = (
                app_resp.status_code == 200
                and app_resp.json()["resolution"]["outcome"] == "MANAGER_APPROVED_DISPATCH"
            )
        finally:
            p2.terminate()
            p2.wait(timeout=10)

    return {
        "os_process_restarted": True,
        "approval_succeeded_after_process_restart": approved_ok,
    }


def run_load_tests() -> Dict[str, Any]:
    api_and_tenant = _measure_concurrent_api_and_tenant_isolation()
    report = {
        "environment": "Local Windows Python/SQLite single-process measurement (not a production cluster benchmark)",
        "limitations": {
            "event_bus_scope": "In-memory single-process EventBus only; multi-worker SSE requires Redis or external pub/sub",
            "database_driver": "SQLite tested locally; PostgreSQL requires separately installing psycopg",
        },
        "bay_scaling": _measure_bay_scaling(),
        "inventory_lock_contention": _measure_10_thread_contention(),
        **api_and_tenant,
        "restart_recovery": _measure_real_process_restart(),
    }
    out_path = Path(__file__).with_name("load_results.json")
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_load_tests(), indent=2))
