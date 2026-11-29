# Contact Reports web app

React and TypeScript. Sign in uses Supabase. All data goes through the FastAPI backend.

## Run

    cp .env.example .env     # same project URL and anon key as the backend
    npm install
    npm run dev              # http://localhost:5173

Backend .env needs FRONTEND_ORIGIN=http://localhost:5173. Never put the service role key here.

## Screens

Agents: New report (/new), My reports (/reports), Report (/reports/:id), Password.
Supervisors: Overview, Reports, Review, Assistant, Users, Audit log.

## Structure

    src/lib/api.ts        every backend call, typed, with one error type
    src/lib/queries.ts    shared data hooks (categories, users, debounce)
    src/auth/             session, profile, route guards
    src/components/       layout, small shared pieces
    src/pages/            one file per screen

## Behaviour worth knowing

* A temporary password after a reset forces the change screen. A new account does not.
* New report keeps one Idempotency-Key until its content changes, so a retry never makes a copy.
* Filters apply as you change them. The search box takes text or an 11 digit phone number.
* Passwords from a new account or reset are shown once and never stored.
* Times are Africa/Lagos.

## Deploy

`npm run build`, then serve `dist` as a single page app (every path returns index.html). Set
VITE_API_URL to the API address and the backend FRONTEND_ORIGIN to the exact site address.
