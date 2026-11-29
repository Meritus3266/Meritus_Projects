# Contact Reporting API (FastAPI)

Backend for the AI Powered Contact Reporting and Analytics System. It covers sign in checks,
report creation, report lists and search, AI sentiment, supervisor analytics, user
management and the natural language assistant.

## Before you start

Apply these in the dev Supabase project SQL editor, in order, if not done already:

* 001 initial schema
* 002 security and integrity fixes (final v4)
* 003 test seed (dev only)
* 005 create_report_atomic
* 007 analysis queue
* 009 analytics
* 011 user management
* 013 new accounts do not force a password change
* 014 request reanalysis
* 016 audit log reading

Run the matching test files after each one: 004 after 002, 006 after 005, 008 after 007,
010 after 009, 012 after 013, 015 after 014, and 017 after 016. Each test file rolls back its own data and ends with a
PASSED message, or stops with a message starting FAIL. Python 3.12 is required.

## Setup

    cd backend
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env

Open `.env` and fill in SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY
and TEST_PASSWORD. The service role key is a server secret: keep it in this file
only, never in the React app, never in Git (`.env` is already in `.gitignore`).

## Run the tests

    pytest -m "not integration"     # 468 offline tests, no network needed
    pytest                          # adds 42 tests against your dev Supabase project

Integration tests create reports starting with "api test" and delete them at the
end. If a run is interrupted, clean up in the SQL editor with:

    delete from public.reports where original_description like 'api test%';

A StarletteDeprecationWarning about httpx is harmless.

## Run the server

    uvicorn app.main:app --reload

Then open http://127.0.0.1:8000/docs to try the endpoints. Click Authorize and paste
an access token (the integration tests show how to sign in as a test user).

## Endpoints (all under /api/v1 except /health)

| Method and path | Who | What |
|---|---|---|
| GET /health | anyone | Liveness check |
| GET /api/v1/me | signed in | Your profile, including whether a password change is required |
| POST /api/v1/me/password | signed in | Choose your own password. Allowed even while a change is required |
| GET /api/v1/categories | signed in | Active categories for the inboxes |
| POST /api/v1/reports | signed in | Create a report. Needs an Idempotency-Key header |
| GET /api/v1/reports | signed in | List visible reports (structured filters, paging) |
| POST /api/v1/reports/search | signed in | Search by text or phone, filters in the body |
| GET /api/v1/reports/{id} | signed in | One report, or 404 |
| GET /api/v1/analytics/overview | supervisor | Totals and sentiment counts for a period, with a comparison |
| GET /api/v1/analytics/breakdown | supervisor | Reports per category and per agent |
| GET /api/v1/analytics/timeseries | supervisor | Counts per day, week or month |
| GET /api/v1/analytics/queue | supervisor | Feedback flagged for review, failed, or still pending |
| POST /api/v1/analytics/reports/{id}/reanalyze | supervisor | Queue a new sentiment analysis for a feedback report |
| GET /api/v1/audit-logs | supervisor | Read the audit log, newest first, with filters and paging |
| GET /api/v1/audit-logs/actions | supervisor | The kinds of entry the log records, with plain labels |
| POST /api/v1/analytics/assistant | supervisor | Ask a question in plain words |
| GET /api/v1/admin/users | supervisor | List users, filter by role or status |
| POST /api/v1/admin/users | supervisor | Create an account. The initial password is shown once |
| PATCH /api/v1/admin/users/{id} | supervisor | Change a role, or switch an account on or off |
| POST /api/v1/admin/users/{id}/reset-password | supervisor | New temporary password. The user must then choose their own |

## Design decisions

* Every request first asks Supabase Auth who the token belongs to, then reads the
  profile with the user's own token. A disabled account cannot see its profile and
  gets 403. This costs one extra call per request; verifying tokens locally
  against Supabase's published signing keys is a later optimisation.
* Reads call the database with the user's token, so Row Level Security and the
  masking rules of get_visible_reports always apply. The service role key is used
  for exactly one thing: create_report_atomic, which the database only allows it to call.
* The agent on a new report always comes from the token, never from the request.
* Phone numbers and search text travel in request bodies, not URLs, so they stay
  out of access logs. This is why text and phone search is POST /reports/search.
* Phone numbers accept digits, spaces and hyphens and must normalise to exactly
  11 digits. The original description is stored exactly as typed.
* Retrying with the same Idempotency-Key returns the original report (200).
  Reusing a key with different content returns 409.
* Dates are calendar days in Africa/Lagos, with the end date included.
* Database messages are never shown to users except our own validation text.
* Every analytics number is calculated by the database from the report records, using the
  caller's own token. A report belongs to the period in which it was submitted. Sentiment
  counts use only the latest analysis of Customer Feedback reports. Pending and failed
  analyses are counted on their own, never as Neutral. Periods run in Africa/Lagos and
  weeks start on Monday.
* The browser may only call the methods in the CORS list in `app/factory.py`. A test checks
  every route against it, so a new route with a new method cannot be blocked by mistake.

## User management

Supervisors create the accounts. There are no invite emails.

* `POST /api/v1/admin/users` creates the sign in and the profile and returns an initial
  password once, in that response only. Give it to the agent. It is never stored or logged.
* The new user signs in with it and can work straight away. Their account turns from
  `invited` to `active` on first sign in. Choosing a new password is optional and done
  with `POST /api/v1/me/password`.
* A password reset is different. `reset-password` sets a new temporary password and the
  user is blocked, by the database itself, until they choose their own.
* A supervisor cannot change or reset their own account here, and the last active
  supervisor cannot be demoted or disabled. Every change is written to the audit log
  without emails or passwords.

## Reanalysis

A supervisor can ask for a Customer Feedback report to be analysed again, for example after a
failed analysis, a result flagged for review, or a change of model:

    POST /api/v1/analytics/reports/{report_id}/reanalyze

It answers 202 with the new job and `already_queued`.

* A new pending analysis is added and the sentiment worker handles it like any other job.
  Earlier results are kept as history, and the new one becomes the latest.
* While it runs, the report counts as pending in analytics and shows no sentiment. If the
  new run fails it counts as failed. The earlier label is not shown in either case.
* If a job for the report is already waiting, no second one is created, so double clicks
  and two supervisors at once make a single job.
* Only reports in a category with analysis enabled (Customer Feedback) can be reanalysed.
  Others get 409, and an unknown report gets 404.
* Each request is written to the audit log with the previous status and sentiment, and no
  report text. Each supervisor may make 30 requests a minute (REANALYSIS_REQUESTS_PER_MINUTE).

## Audit log

Supervisors can read the audit log, which records who did what and when. It is read only
here, and the database does not allow entries to be changed or deleted.

    GET /api/v1/audit-logs?action=user.role_changed&start_date=2026-11-01&end_date=2026-11-30

* Newest first. Filters: action, entity_type, entity_id, actor_id, start_date and end_date
  (Africa/Lagos days, end day included), plus limit (up to 200) and offset.
* Each entry has the actor's name and, for entries about a user, that user's name. An entry
  with no actor means the user acted on their own account, for example choosing their own
  password.
* Entries carry small facts only, such as a role change from and to, or the previous result
  of a reanalysis. They never hold report text, phone numbers, emails or passwords.
* `GET /api/v1/audit-logs/actions` lists the kinds of entry with plain labels for a filter.
  An entry kind missing from that list is still returned, shown under its raw name. A live
  test fails when that happens, as a reminder to add its label in `app/services/audit.py`.

## AI sentiment worker (Gemini)

New Customer Feedback reports get a `pending` analysis row. A separate worker
process turns each one into Positive, Negative or Neutral with a confidence score.

Setup:

1. Create a Gemini API key in a Google Cloud project that has BILLING enabled.
   Google's terms for the free quota let it use submitted text to improve its
   products and let people read it. The paid terms do not. Feedback text can
   contain personal details, so use a paid key.
2. In `.env` set GEMINI_API_KEY and GEMINI_MODEL. Choose a current Flash or
   Flash-Lite model from https://aistudio.google.com. Model names change, so the
   name is never hard coded here.
3. Check the key and model without touching the database:

       python -m app.workers.check_gemini

4. Run the worker:

       python -m app.workers.sentiment            # keeps running
       python -m app.workers.sentiment --once     # handles what is due, then exits

How it behaves:

* The queue is the `report_analysis` table itself. The pending row is created in the
  same database transaction as the report, so no report can exist without its job.
  Jobs are leased: if a worker crashes, the lease expires and another picks the job up.
  Any number of workers can run at once without taking the same job.
* Only the feedback text goes to Gemini, never the phone number or agent.
* A result is flagged `review_required` when the model says the text is ambiguous or
  its confidence is below REVIEW_CONFIDENCE_THRESHOLD (0.75 to start). Choose the real
  threshold by testing on human reviewed messages.
* Temporary problems (busy, rate limits, bad output) retry after 30s, 60s, 120s and so
  on, up to 5 attempts, then the job is marked `failed`. Content blocked by Gemini is
  marked `failed` at once. A failed job never gets a made up label.
* A wrong key or model name stops the worker and gives the jobs back untouched.

See failed jobs (SQL editor):

    select r.id, a.attempts, a.last_error
    from public.report_analysis a join public.reports r on r.id = a.report_id
    where a.analysis_status = 'failed' and a.is_latest;

Put one back in the queue after fixing the cause:

    update public.report_analysis
    set analysis_status = 'pending', attempts = 0, next_attempt_at = now(), last_error = null
    where id = 'THE_ANALYSIS_ID';

If a new database function is reported as not found, run `notify pgrst, 'reload schema';`.

## Natural language assistant

Supervisors can ask questions in plain words: `POST /api/v1/analytics/assistant`

    {"question": "How many negative feedback reports did we get this week?"}

It returns `status` (answered, needs_clarification or unsupported), the `answer` in plain
words, how the question was understood (`interpretation`), the exact figures from the
database (`data`), and the existing API call that lists the reports behind them (`drilldown`).
An optional `history` list of earlier turns lets "what about last week?" make sense.

How it stays accurate:

* Gemini only fills in a form: which approved report to run, and for which period. It cannot
  write a query, run anything else, or produce a number.
* The database calculates every figure, using the same functions as the dashboard, with the
  supervisor's own token.
* The wording of every answer comes from fixed templates filled with those figures, so the
  assistant cannot misquote or invent a number. Free text from the model is never shown.
* Dates are worked out by the server (weeks run Monday to Sunday in Africa/Lagos), not by the model.
* Phone numbers are removed from the question before it is sent, and no report text, names
  or figures are sent to Gemini at all. Only the question, recent turns and today's date.
* The question text is never logged. Each person can ask 20 questions a minute (ASSISTANT_REQUESTS_PER_MINUTE).
* Vague questions get a clarifying question. Predictions, customer lookups and anything that
  would change data are politely declined.

Check how your model understands questions (no database needed):

    python -m app.workers.check_assistant

It runs fifteen sample questions and marks any that Gemini understands differently from
what is expected. Run it after changing GEMINI_MODEL or ASSISTANT_MODEL.

## Not built yet

Shared rate limiting across several servers, and the React app.
