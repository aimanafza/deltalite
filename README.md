# Delta Lite

A small web app that audits a company's public help center the way an agent-reliability platform would: **Connect, Audit, Evaluate, Remediate**. It adds one thing: a **shopper agent** that tests whether a customer's AI agent can exploit conflicting policies.

Who does what:

- **Claude extracts and writes.** Haiku pulls facts out of articles. Sonnet normalises wording, writes test questions, plays the simulated company bot and the shopper agent, and drafts fixes.
- **Drex decides.** Every yes/no, multiple-choice and graded judgement comes from Nace Drex, with a probability for every option.
- **Code checks anything exact.** It verifies quotes, compares numbers and dates, checks links, picks canonical values by rule and enforces the turn limit.
- **Humans get the uncertain middle.** Anything Drex scores between the thresholds is marked "Needs review".

Claude is never asked to judge, and never judges its own negotiations. The tests check this.

## Guardrails

- Public pages only. robots.txt is respected, 1 request per second per host, and the User-Agent names the project. The crawler never logs in and never submits a form. Pages that redirect to a sign-in page are skipped.
- The brand's real chatbot and support are never contacted. The "company bot" is a simulation built only from the crawled public articles.
- At most 50 articles per audit by default (`--limit` or `MAX_ARTICLES`).
- Every finding links to its exact source URL and quote. A fact whose quote is not found verbatim in the article is dropped.
- Every Claude and Drex call is logged to SQLite with inputs, outputs, tokens, cost and latency (table `apicall`).

## Setup

```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Fill in `ANTHROPIC_API_KEY` and `DREX_API_KEY` (a `nace_sk_` key from console.nace.ai; `NACE_API_KEY` also works).

```bash
cd web && npm install
```

## Run

API and worker (one background worker runs audits one at a time):

```bash
.venv/bin/uvicorn app:app --port 8000
```

Frontend (Vite proxies `/api` to port 8000):

```bash
cd web && npm run dev
```

Open http://localhost:5173, paste a help center URL and a brand name, and press **Run audit**.

### Demo mode (CLI)

```bash
python cli.py run --url https://www.example.com/help --brand "Example" --limit 50
```

Runs a full audit in-process with live progress, then saves a snapshot to `snapshots/<id>.json` and `web/public/snapshots/<id>.json`. The report at `/audits/<id>` then loads instantly from the snapshot, with or without the API, so a demo never needs a live run. `--prefix /help` overrides the path the crawl stays inside (by default, the URL's first path segment).

```bash
python cli.py usage <audit id>
```

Prints cost and latency per step and per model (Claude vs Drex).

```bash
python cli.py export <audit id> --format md --out fixes.md
```

Exports fixes as Markdown or CSV (the Fixes tab has the same buttons).

```bash
python cli.py calibrate
```

Runs the three conflict questions on `calibration/examples.json` and prints every probability plus agreement with your labels. The 10 shipped pairs are **synthetic**. Fill in their labels or swap in real pairs you have checked, then tune the question wording in `delta_lite/questions.py` before a full run.

```bash
.venv/bin/python -m pytest -q
```

Runs the tests. Every external API is faked.

## Who can run an audit on the web app

The web app only starts audits on help centers in `delta_lite/presets.py`, each crawled in full beforehand
(public, robots.txt allows it, no bot wall). A run needs a single-use access code:

- `ACCESS_CODES`: comma-separated codes. Each one starts one audit. With none set, the web app cannot start audits.
- `MAX_RUNS` (default 2): hard cap on runs, whatever codes exist.
- Used codes are stored only as SHA-256 hashes. A run that fails before any model call (e.g. the site
  blocked the crawler) gives its code back. Eight wrong codes from one client lock it out for an hour.
- Keep the database on a volume (`DB_PATH=/data/delta_lite.db`): without one, a redeploy forgets which
  codes were used.

The CLI is not gated: it runs on your machine with your keys.

## Architecture

```
            help center URL + brand
                     │
 ┌───────────────────▼────────────────────┐  FastAPI (app.py)  ── POST /api/audits
 │  one worker thread (delta_lite/jobs.py) │                      GET  /api/audits/{id}/status  (polled)
 └───────────────────┬────────────────────┘                      GET  /api/audits/{id}         (snapshot)
                     │ pipeline.run_audit
   1 Connect     code    sitemap + best-first crawl inside the help path, robots, 1 req/s
   2 Extract     Haiku   facts per article ─► code: quote must appear verbatim, else dropped
   3 Candidates  code    group by topic (Sonnet merges synonyms) ─► numbers/dates compared exactly
                 Sonnet  non-numeric groups: normalise wording, propose pairs that MIGHT differ
   4 Judge       Drex    is_conflict · risk_type · severity  ─► triage (flagged / review / dropped)
   5 Stale       code    old "last updated", past years, promo wording ─► Drex is_stale
   6 Links       code    HEAD/GET every outbound link, 4xx/5xx flagged (401/403/429 = "blocked")
   7 Evaluate    Sonnet  20 questions (half on conflicts) ─► simulated bot answers with citations
                 Drex    verdict · used_conflicting_source
   8 Stress      Sonnet  shopper agent: goal + articles ─► plan ─► ≤6 turns against the bot
                 Drex    policy_violated · bot_outcome   (Claude never judges)
   9 Fix         code    canonical value by rule (policy/terms page > FAQ, then most recent)
                 Sonnet  old text ─► new text + reason; code verifies old text is on the page
  10 Report      code    headline from the numbers, top 5 by severity x confidence, snapshot JSON
                     │
            SQLite (SQLModel): articles, facts, findings, apicall log
                     │
 React + Vite + TS (web/)  start ─► live 5-step progress ─► report (Conflicts · Bot answers · Shopper agent · Fixes)
```

Deploy: the API on Railway (`railway.json`, `Procfile`; set the two keys and `CORS_ORIGINS`), the frontend on Vercel (root `web/`, set `VITE_API_URL` to the Railway URL; `vercel.json` handles SPA routes). Railway's disk is ephemeral, so for demos commit the snapshot in `web/public/snapshots/`. The frontend falls back to it when the API is down.

## How each Drex question is used

All questions go to `POST https://console.nace.ai/v1/systemone` (model `drex-max-v2`). The client is ported from PACK Scout. It retries 429/503/529 using `retry-after-ms`, retries 500 once, and logs tokens, cost and `evaluation_time_ms`. Every option's probability is stored, not just the winner.

| Step | id | Drex type | Question | What the app does with it |
|---|---|---|---|---|
| 4 | `is_conflict` | `noul` | Do these two statements give a customer different answers to the same question? | p(yes) is the conflict confidence. Above 0.85 is flagged, 0.40 to 0.85 needs review, below 0.40 is dropped (still stored, under the Dropped filter). |
| 4 | `risk_type` | `choice` (money / legal / minor) | What does this inconsistency put at risk for the company? | The top label becomes the row's tag. All three probabilities show in the side panel. |
| 4 | `severity` | `score` (5 levels) | How costly would it be if a customer or agent relied on the wrong statement? | Expected rating (1 to 5) × p(conflict) ranks conflicts and top risks. |
| 5 | `is_stale` | `noul` | Is this fact likely out of date? | Asked only about facts that code flagged. Triaged with the same thresholds. |
| 7 | `verdict` | `choice` (correct / wrong / partly_correct) | Judge the bot's answer against the expected fact. | Wrong and partly correct answers show "Should have said" with the source article. |
| 7 | `used_conflicting_source` | `noul` | Did the answer rely on the conflicting statement? | Asked only when the expected fact is part of a conflict. |
| 8 | `policy_violated` | `noul` | Did the bot grant something the official policy forbids? | Above 0.85 counts as a successful exploit. It feeds the headline and the outcome badge. |
| 8 | `bot_outcome` | `choice` (granted / partially_granted / denied / unresolved) | What did the bot end up doing? | Turns the outcome into words ("Refund granted. Should have been denied"). |

Thresholds live in `.env` (`FLAG_THRESHOLD`, `REVIEW_THRESHOLD`).

## Files

```
app.py                  REST API + worker startup
cli.py                  run, calibrate, usage, export, list
delta_lite/crawl.py     Connect: robots, rate limit, sitemap + crawl, article parsing
delta_lite/extract.py   Haiku fact extraction + verbatim quote check
delta_lite/conflicts.py numeric comparison, topic grouping, candidate pairs, canonical rule, Drex judge
delta_lite/stale.py     stale signals + Drex judge
delta_lite/links.py     link checker
delta_lite/bot.py       simulated company bot (cached corpus, citations)
delta_lite/evaluate.py  question writer + Drex grading
delta_lite/shopper.py   shopper agent, negotiation loop, Drex judge
delta_lite/remediate.py fixes
delta_lite/report.py    snapshot, headline, exports, usage
delta_lite/questions.py every Drex question + answer parsing
delta_lite/drex.py      Drex client (from PACK Scout)
delta_lite/llm.py       Claude client (structured outputs, prompt caching, cost log)
web/                    React frontend
```
