"""End to end demo with the real Gemini model and your dev Supabase project.

    python -m app.workers.demo_flow                       # uses a built in sample
    python -m app.workers.demo_flow "your own feedback"   # uses your text
    python -m app.workers.demo_flow --keep                # keep the report afterwards

It signs in as the test agent, creates a Customer Feedback report through the real
API, runs the sentiment worker on that one report, then shows what supervisors and
the database see. The test report is deleted at the end unless you pass --keep.
Needs TEST_PASSWORD in .env as well as the Supabase and Gemini settings.
"""

import asyncio
import os
import sys
import uuid

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.supabase import SupabaseClient
from app.factory import create_app
from app.services.gemini import GeminiClassifier
from app.workers.sentiment import SentimentWorker

DEFAULT_TEXT = "The agent was polite, but I was transferred three times and my problem is still not solved."


def _service_headers(key: str) -> dict:
    headers = {"apikey": key}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _sign_in(settings, email: str, password: str) -> str:
    r = httpx.post(
        f"{settings.base_url}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": settings.supabase_anon_key},
        json={"email": email, "password": password},
        timeout=30,
    )
    if r.status_code != 200:
        sys.exit(f"Could not sign in as {email}. Check TEST_PASSWORD in .env.")
    return r.json()["access_token"]


async def _run_worker(settings, report_id: str) -> int:
    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as http:
        worker = SentimentWorker(
            SupabaseClient(settings, http),
            GeminiClassifier(settings, http),
            threshold=settings.review_confidence_threshold,
        )
        return await worker.run_batch(report_id=report_id)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep = "--keep" in sys.argv
    text = args[0] if args else DEFAULT_TEXT

    settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_model:
        sys.exit("Set GEMINI_API_KEY and GEMINI_MODEL in .env first.")
    password = os.environ.get("TEST_PASSWORD") or dotenv_values(".env").get("TEST_PASSWORD")
    if not password:
        sys.exit("Set TEST_PASSWORD in .env first.")

    agent = {"Authorization": f"Bearer {_sign_in(settings, 'agent.a@example.com', password)}"}
    supervisor = {"Authorization": f"Bearer {_sign_in(settings, 'supervisor@example.com', password)}"}

    with TestClient(create_app(settings)) as api:
        categories = api.get("/api/v1/categories", headers=agent).json()
        feedback_id = next(c["id"] for c in categories if c["name"] == "Customer Feedback")

        created = api.post(
            "/api/v1/reports",
            json={
                "category_id": feedback_id,
                "customer_phone": "0805 555 0002",
                "original_description": f"api test demo: {text}",
            },
            headers={**agent, "Idempotency-Key": f"demo-{uuid.uuid4().hex}"},
        )
        if created.status_code != 201:
            sys.exit(f"Creating the report failed: HTTP {created.status_code} {created.text}")
        report_id = created.json()["id"]
        print(f"1. Report created, status {created.json()['status']}, analysis {created.json()['analysis_status']}")
        print(f"   Text: {text}")

        before = api.get(f"/api/v1/reports/{report_id}", headers=supervisor).json()
        print(f"2. Supervisor sees sentiment before the worker runs: {before['sentiment']}  (should be None)")

        handled = asyncio.run(_run_worker(settings, report_id))
        print(f"3. Worker handled {handled} job(s)")

        after = api.get(f"/api/v1/reports/{report_id}", headers=supervisor).json()
        print(f"4. Supervisor sees sentiment after: {after['sentiment']}")

        rows = httpx.get(
            f"{settings.base_url}/rest/v1/report_analysis",
            params={"report_id": f"eq.{report_id}", "select": "analysis_status,sentiment,confidence,review_required,analysis_version,attempts,last_error"},
            headers=_service_headers(settings.supabase_service_role_key),
            timeout=30,
        ).json()
        print(f"5. Stored analysis: {rows[0] if rows else 'none'}")

        if keep:
            print(f"\nKept report {report_id}.")
        else:
            httpx.delete(
                f"{settings.base_url}/rest/v1/reports",
                params={"id": f"eq.{report_id}"},
                headers=_service_headers(settings.supabase_service_role_key),
                timeout=30,
            )
            print("\nTest report deleted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
