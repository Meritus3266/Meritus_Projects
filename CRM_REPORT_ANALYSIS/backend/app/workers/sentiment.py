"""Background worker that turns pending analysis rows into sentiment results.

Run it as a separate process from the API:

    python -m app.workers.sentiment            # keep running, polling for jobs
    python -m app.workers.sentiment --once     # process everything due, then exit

Several copies can run at once. The database hands each job to only one of them
and takes it back if a worker crashes, so jobs are never lost or analysed twice.
"""

import asyncio
import logging
import signal
import sys
from typing import Protocol
from uuid import UUID

import httpx

from app.core.config import Settings, get_settings
from app.core.supabase import PostgrestError, SupabaseClient, UpstreamUnavailable
from app.services.gemini import (
    GeminiClassifier,
    ProviderBlocked,
    ProviderMisconfigured,
    ProviderRejected,
    ProviderRetryable,
)
from app.services.sentiment import InvalidModelOutput, parse_model_output

log = logging.getLogger("app.worker")


class Classifier(Protocol):
    model_label: str

    async def classify(self, description: str) -> str: ...


class WorkerFatal(Exception):
    """A problem that affects every job (for example a wrong API key). The worker stops."""


def backoff_seconds(attempt: int) -> int:
    """30s, 60s, 120s, 240s ... capped at 15 minutes."""
    return min(30 * 2 ** max(attempt - 1, 0), 900)


class SentimentWorker:
    def __init__(
        self,
        sb: SupabaseClient,
        classifier: Classifier,
        *,
        threshold: float = 0.75,
        batch_size: int = 5,
        lease_seconds: int = 120,
        max_attempts: int = 5,
    ):
        self.sb = sb
        self.classifier = classifier
        self.threshold = threshold
        self.batch_size = batch_size
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts

    async def claim(self, report_id: UUID | str | None = None) -> list[dict]:
        params: dict = {
            "p_limit": self.batch_size,
            "p_lease_seconds": self.lease_seconds,
            "p_max_attempts": self.max_attempts,
        }
        if report_id is not None:
            params["p_report_id"] = str(report_id)
        return await self.sb.service_rpc("claim_analysis_jobs", params)

    async def _fail(self, job_id: str, message: str, *, final: bool, retry_after: float = 60) -> str:
        status = await self.sb.service_rpc(
            "fail_analysis",
            {
                "p_analysis_id": job_id,
                "p_error": message,
                "p_retry_after_seconds": int(retry_after),
                "p_final": final,
                "p_max_attempts": self.max_attempts,
            },
        )
        log.warning("analysis %s -> %s (%s)", job_id, status, message)
        return "failed" if status == "failed" else "retry"

    async def process(self, job: dict) -> str:
        """Handle one claimed job. Returns completed, retry, failed or skipped."""
        job_id = job["job_id"]
        attempt = int(job["job_attempt"])
        try:
            raw = await self.classifier.classify(job["job_description"])
            result = parse_model_output(raw, self.threshold)
        except ProviderMisconfigured as exc:
            # Not this job's fault: give it back without using up an attempt.
            await self.sb.service_rpc("release_analysis_job", {"p_analysis_id": job_id})
            raise WorkerFatal(str(exc)) from exc
        except ProviderBlocked as exc:
            return await self._fail(job_id, f"Blocked by the AI provider: {exc}", final=True)
        except ProviderRejected as exc:
            return await self._fail(job_id, f"Rejected by the AI provider: {exc}", final=True)
        except ProviderRetryable as exc:
            wait = exc.retry_after if exc.retry_after else backoff_seconds(attempt)
            return await self._fail(job_id, str(exc), final=False, retry_after=wait)
        except InvalidModelOutput as exc:
            return await self._fail(
                job_id, f"Invalid model output: {exc}", final=False, retry_after=backoff_seconds(attempt)
            )

        stored = await self.sb.service_rpc(
            "complete_analysis",
            {
                "p_analysis_id": job_id,
                "p_sentiment": result.sentiment,
                "p_confidence": result.confidence,
                "p_review_required": result.review_required,
                "p_summary": None,
                "p_version": self.classifier.model_label,
            },
        )
        if stored:
            log.info("analysis %s completed (review_required=%s)", job_id, result.review_required)
            return "completed"
        return "skipped"

    async def run_batch(self, report_id: UUID | str | None = None) -> int:
        """Claim and process one batch. Returns how many jobs were handled."""
        jobs = await self.claim(report_id)
        for index, job in enumerate(jobs):
            try:
                await self.process(job)
            except WorkerFatal:
                for rest in jobs[index + 1 :]:
                    await self.sb.service_rpc("release_analysis_job", {"p_analysis_id": rest["job_id"]})
                raise
        return len(jobs)

    async def run_forever(self, stop: asyncio.Event, poll_seconds: float) -> None:
        while not stop.is_set():
            handled = 0
            try:
                handled = await self.run_batch()
            except (UpstreamUnavailable, PostgrestError) as exc:
                log.error("queue call failed: %s", type(exc).__name__)
            if handled < self.batch_size:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
                except asyncio.TimeoutError:
                    pass


async def _amain(once: bool) -> int:
    settings: Settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_model:
        print("Set GEMINI_API_KEY and GEMINI_MODEL in .env before starting the worker.", file=sys.stderr)
        return 2

    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as http:
        worker = SentimentWorker(
            SupabaseClient(settings, http),
            GeminiClassifier(settings, http),
            threshold=settings.review_confidence_threshold,
            batch_size=settings.worker_batch_size,
            lease_seconds=settings.worker_lease_seconds,
            max_attempts=settings.worker_max_attempts,
        )
        try:
            if once:
                while await worker.run_batch():
                    pass
                return 0

            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stop.set)
            log.info("sentiment worker started (model %s)", settings.gemini_model)
            await worker.run_forever(stop, settings.worker_poll_seconds)
            log.info("sentiment worker stopped")
            return 0
        except WorkerFatal as exc:
            print(f"Worker stopped: {exc}", file=sys.stderr)
            return 1


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(asyncio.run(_amain(once="--once" in sys.argv)))


if __name__ == "__main__":
    main()
