import asyncio
import json

import pytest

from app.core.supabase import UpstreamUnavailable
from app.services.gemini import (
    ProviderBlocked,
    ProviderMisconfigured,
    ProviderRejected,
    ProviderRetryable,
)
from app.workers.sentiment import SentimentWorker, WorkerFatal, backoff_seconds


def good(sentiment="Positive", confidence=0.9, ambiguous=False):
    return json.dumps({"sentiment": sentiment, "confidence": confidence, "ambiguous": ambiguous})


def job(n=1, attempt=1, text="great service"):
    return {"job_id": f"job-{n}", "job_report_id": f"report-{n}", "job_description": text, "job_attempt": attempt}


class FakeQueue:
    """Stands in for SupabaseClient: records every queue call."""

    def __init__(self, jobs=None, complete_result=True):
        self.jobs = list(jobs or [])
        self.complete_result = complete_result
        self.calls = []

    async def service_rpc(self, function, body):
        self.calls.append((function, body))
        if function == "claim_analysis_jobs":
            taken, self.jobs = self.jobs[: body["p_limit"]], self.jobs[body["p_limit"] :]
            return taken
        if function == "complete_analysis":
            return self.complete_result
        if function == "fail_analysis":
            return "failed" if body["p_final"] else "pending"
        if function == "release_analysis_job":
            return True
        raise AssertionError(function)

    def of(self, function):
        return [body for name, body in self.calls if name == function]


class FakeClassifier:
    model_label = "fake-model|sentiment-v1"

    def __init__(self, *script):
        self.script = list(script)
        self.seen = []

    async def classify(self, description):
        self.seen.append(description)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def worker(queue, classifier, **kw):
    return SentimentWorker(queue, classifier, **kw)


def run(coro):
    return asyncio.run(coro)


def test_successful_job_is_completed_with_validated_result():
    q, c = FakeQueue([job()]), FakeClassifier(good("Negative", 0.88))
    assert run(worker(q, c).run_batch()) == 1
    done = q.of("complete_analysis")[0]
    assert done == {
        "p_analysis_id": "job-1",
        "p_sentiment": "Negative",
        "p_confidence": 0.88,
        "p_review_required": False,
        "p_summary": None,
        "p_version": "fake-model|sentiment-v1",
    }
    assert not q.of("fail_analysis")


def test_the_model_sees_the_exact_original_text_only():
    q, c = FakeQueue([job(text="  exactly this  ")]), FakeClassifier(good())
    run(worker(q, c).run_batch())
    assert c.seen == ["  exactly this  "]


def test_low_confidence_and_ambiguous_results_are_flagged():
    q = FakeQueue([job(1), job(2)])
    c = FakeClassifier(good(confidence=0.4), good(confidence=0.95, ambiguous=True))
    run(worker(q, c, threshold=0.75).run_batch())
    flags = [b["p_review_required"] for b in q.of("complete_analysis")]
    assert flags == [True, True]


def test_threshold_comes_from_the_worker_setting():
    q, c = FakeQueue([job()]), FakeClassifier(good(confidence=0.8))
    run(worker(q, c, threshold=0.9).run_batch())
    assert q.of("complete_analysis")[0]["p_review_required"] is True


def test_invalid_model_output_is_retried_with_backoff_not_stored():
    q, c = FakeQueue([job(attempt=2)]), FakeClassifier("this is not json")
    run(worker(q, c).run_batch())
    assert not q.of("complete_analysis")
    failure = q.of("fail_analysis")[0]
    assert failure["p_final"] is False
    assert failure["p_retry_after_seconds"] == backoff_seconds(2) == 60
    assert failure["p_error"].startswith("Invalid model output")


def test_temporary_provider_problem_is_retried():
    q, c = FakeQueue([job(attempt=1)]), FakeClassifier(ProviderRetryable("provider returned HTTP 503"))
    run(worker(q, c).run_batch())
    failure = q.of("fail_analysis")[0]
    assert failure["p_final"] is False and failure["p_retry_after_seconds"] == 30


def test_provider_retry_after_overrides_backoff():
    q, c = FakeQueue([job()]), FakeClassifier(ProviderRetryable("rate limited", retry_after=77))
    run(worker(q, c).run_batch())
    assert q.of("fail_analysis")[0]["p_retry_after_seconds"] == 77


@pytest.mark.parametrize("error", [ProviderBlocked("blocked"), ProviderRejected("rejected")])
def test_blocked_or_rejected_input_fails_permanently(error):
    q, c = FakeQueue([job()]), FakeClassifier(error)
    run(worker(q, c).run_batch())
    failure = q.of("fail_analysis")[0]
    assert failure["p_final"] is True
    assert not q.of("complete_analysis")


def test_failure_messages_do_not_contain_customer_text():
    q = FakeQueue([job(text="my secret account story")])
    c = FakeClassifier(ProviderBlocked("the provider blocked the input"))
    run(worker(q, c).run_batch())
    assert "secret" not in q.of("fail_analysis")[0]["p_error"]


def test_misconfiguration_stops_the_worker_and_returns_every_claimed_job():
    q = FakeQueue([job(1), job(2), job(3)])
    c = FakeClassifier(ProviderMisconfigured("check GEMINI_API_KEY"))
    with pytest.raises(WorkerFatal):
        run(worker(q, c).run_batch())
    released = [b["p_analysis_id"] for b in q.of("release_analysis_job")]
    assert released == ["job-1", "job-2", "job-3"]
    assert not q.of("fail_analysis") and not q.of("complete_analysis")


def test_one_bad_job_does_not_stop_the_others():
    q = FakeQueue([job(1), job(2), job(3)])
    c = FakeClassifier(good("Positive"), "garbage", good("Neutral"))
    assert run(worker(q, c).run_batch()) == 3
    assert [b["p_sentiment"] for b in q.of("complete_analysis")] == ["Positive", "Neutral"]
    assert len(q.of("fail_analysis")) == 1


def test_job_already_completed_elsewhere_is_skipped_quietly():
    q, c = FakeQueue([job()], complete_result=False), FakeClassifier(good())
    assert run(worker(q, c).process(job())) == "skipped"


def test_claim_uses_the_configured_limits():
    q, c = FakeQueue([]), FakeClassifier()
    run(worker(q, c, batch_size=7, lease_seconds=200, max_attempts=3).run_batch())
    assert q.of("claim_analysis_jobs")[0] == {"p_limit": 7, "p_lease_seconds": 200, "p_max_attempts": 3}


def test_claim_can_target_one_report():
    q, c = FakeQueue([]), FakeClassifier()
    run(worker(q, c).run_batch(report_id="abc"))
    assert q.of("claim_analysis_jobs")[0]["p_report_id"] == "abc"


def test_empty_queue_handles_nothing():
    assert run(worker(FakeQueue([]), FakeClassifier()).run_batch()) == 0


def test_backoff_grows_and_is_capped():
    assert [backoff_seconds(n) for n in (1, 2, 3, 4, 5, 6, 7, 8)] == [30, 60, 120, 240, 480, 900, 900, 900]


def test_run_forever_survives_a_database_outage_and_stops_on_request():
    class Flaky(FakeQueue):
        async def service_rpc(self, function, body):
            self.calls.append((function, body))
            raise UpstreamUnavailable()

    async def go():
        q = Flaky()
        w = worker(q, FakeClassifier())
        stop = asyncio.Event()
        task = asyncio.create_task(w.run_forever(stop, poll_seconds=0.05))
        await asyncio.sleep(0.2)
        stop.set()
        await asyncio.wait_for(task, timeout=2)
        return len(q.calls)

    assert run(go()) >= 2
