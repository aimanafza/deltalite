# Build notes

A running log of what changed, what failed and why. Newest entries at the bottom.

## 2026-12-22: first build

### Brand check before any crawl
- **The RealReal: not crawlable under the guardrails.** `support.therealreal.com` redirects every page, including `/support/solutions`, to an Okta/Freshworks SSO sign-in, so the help center is no longer public. `www.therealreal.com/help`, `/faq`, `/returns` and `/terms` return 403 "Access to this page has been denied" (a PerimeterX bot wall) to a crawler that names itself. Getting past either would mean logging in or disguising the crawler, and both break the rules. Decision: don't audit The RealReal.
- **Vinted: public.** `vinted.com/help` returns 200, and robots.txt allows `/help` for `User-agent: *`. Note: it blocks several AI-company crawlers by name, and sets `Content-Signal: ai-train=no, search=yes, ai-input=yes` for everyone else. Delta Lite uses its own User-Agent and only feeds pages into a one-off analysis (ai-input), which is allowed. Worth saying out loud in a demo. Help articles are server-rendered inside `<article>`, and links to other articles are embedded in inline JSON, so the crawler also scans quoted `/help/...` paths. Pages show no last-updated date, so the stale step relies on years and promo wording there.
- Also probed: ThredUp help (403), Depop's helpshift URL (404), Poshmark (TLS error from this machine), eBay help (200, public).

### Scoring model
- Read the scoring model's API reference before writing new question types. PACK Scout already used yes/no and score questions. New here is the choice type, whose `criteria` is an object `{label: description}` (no `options` field). Answers carry `probabilities` keyed by label.
- Ported PACK Scout's client. Changes: retry 500 once (per the docs) and 502/504 like capacity errors, retry transport errors, take `evaluation_time_ms` as the logged latency, and keep our round trip in the response log.
- First real calibration run (10 synthetic pairs, about $0.0002 in total, 84–167 ms each). Same fee worded differently: 0.004. Different questions: 0.059. "Final sale not returnable" vs "returnable with a paid add-on": 0.656, so Needs review, the RealReal-style nuance. **To tune:** `risk_type` labelled "cancel any time vs never" and "handbags final sale" as *minor*. The money description may need to name cancellations and final-sale status explicitly.

### Language model
- Two sizes: a small, fast model for extraction and a larger one for everything else. Every call uses structured outputs (a JSON schema), so no output parsing guesswork. Calls to the larger model carry a server-side fallback in case of a refusal. The small model has none, so a refusal there is logged and that one article is skipped.
- No sampling parameters are used.
- Prompt caching: the article corpus is the first system block for both the company bot and the shopper agent, so they share one cache entry per audit. Each article is also a cached block in its extraction call.
- **Choice: whole corpus instead of a retrieval index.** At 50 articles the corpus fits easily. Cache reads cost a tenth of input, and the bot sees conflicting pages side by side, which is the failure we want to expose. Past ~600k characters the bot switches to keyword retrieval of the top 8 articles.
- Real smoke test on one Vinted article: 5 facts, all quotes verified, $0.0005 (small model). Bot answer with a correct citation, $0.003 (larger model).

### Design decisions
- **Quote check** normalises only whitespace, Unicode forms, curly quotes and dashes. A changed word or number fails. Failed facts stay in the DB (`quote_ok = false`) for the record but never reach a later step. The report shows how many were rejected.
- **Numeric conflicts are code-only.** Durations are converted to days, money is compared only within one currency, percentages only with percentages. "2 weeks" vs "14 days" is not a conflict. A bare number with no unit is never compared.
- **Canonical value** is chosen by a code rule, not by a model: a policy or terms page beats an FAQ, then the most recently updated page wins. If neither decides, the fix says a human must choose.
- **Headline** is built from the numbers by code, in priority order: exploits, then flagged conflicts, then wrong bot answers.
- **Exploit = scored p(policy_violated) > 0.85.** The 0.40–0.85 band is shown as "need review" and never counted as a win.
- **Broken links:** 401/403/429 are counted as "blocked", not broken, because bot walls (like The RealReal's) would otherwise look like broken links.
- **One fix per sentence:** a stale fact that is also part of a confirmed conflict gets only the conflict fix. (Found in the UI check: the same FAQ sentence had two near-identical fixes.)

### Things that failed along the way
- Homebrew `node` on this machine is broken (missing `libllhttp`). Used the nvm install (v22) for the frontend.
- The preview tool reads the launch config from the parent `code/` folder, so the project-local one was ignored. Added `delta-lite-web` and `delta-lite-api` there. That exposed relative paths: the server would have written `delta_lite.db` in whatever folder it started in, so DB and snapshot paths are now resolved from the project folder.

## 2026-12-22: eBay attempt

- **eBay: blocked by a CAPTCHA, not by robots.txt.** robots.txt allows `/help`, even for the AI crawlers it otherwise blocks (`Disallow: /` then `Allow: /help`). The help home (`/help/home`) loaded, but after about 4 requests one second apart, every page redirected to `/splashui/captcha` ("Security Measure | eBay"). One check a few minutes later got the same. Article URLs carry their id in the query (`?id=4259`), so the crawler's query stripping would also need a change there. Moot while the CAPTCHA is up.
- **Fix that came out of it:** the crawler now spots bot challenges (CAPTCHA URLs, 401/403/429, titles like "Security Measure" or "Access denied") and stops instead of reading the challenge page as an article. If it is blocked before any article, the audit fails with a clear message. If it is blocked mid-crawl, it keeps the articles it already has and says so. It never retries past a challenge. Two tests cover this.

## 2026-12-22: Vinted US run (audit `7fae6b91`)

- **Crawl:** 50 articles from 64 pages at 1 request per second, with no blocks or challenges. The best-first queue picked mostly money pages (fees, refunds, cancelling, returns, chargebacks, wallet, withdrawals, seller compensation, sales tax).
- **Numbers:** 210 facts with 1 quote rejected; 80 candidate pairs judged, giving 4 flagged, 9 for review and 67 dropped; 0 stale facts (Vinted pages show no dates); 1 broken link (`vinted.com/1490`, 404, linked from "What you can sell on Vinted"); 1 wrong and 1 partly correct bot answer out of 20.
- **Stopped early:** the language-model account reached its monthly API usage limit during the stress test ("You will regain access on 2027-01-01"). The shopper agent ran 1 of 20 scenarios, and no fixes were written. Spend up to that point was $1.49 over 225 calls: $1.49 on the language model, $0.002 on scoring.
- **Checked by hand against the live pages:** "Cancelling an order" says tracking "may take up to 24 hours to show up". "Tracking a package", "I can't send the item on time" and "How delivery works" all say up to 48 hours. All four quotes are live, word for word. The one wrong bot answer is the same question: the bot said 48 hours. The 4 vs 5 business days withdrawal pair is **not** a real conflict. "4 business days" is the *processing* time for non-EUR/GBP withdrawals, while "5 business days" is the time until money *arrives*. The scoring model put it just over the flag line (0.87). It is a calibration example to add.
- **Changes because of this run:**
  - Account-level model errors (usage limit, credits, auth) now stop the job. Before, every remaining item was "skipped" one by one, which made a crippled run look complete.
  - `python cli.py resume <id> --from evaluate|stress|fix` finishes a stored audit without re-crawling or re-extracting. Earlier results are kept, and the step being rerun is replaced.
  - A new code rule for conflicts with no deciding page: for **numeric** conflicts, the value stated on more distinct pages is canonical (for example, 48 hours on 3 pages vs 24 hours on 1). Ties and wording conflicts still go to a human.
  - The shopper outcome badge now uses the same thresholds as triage. The one run (p=0.67) was labelled "Should have been denied" while being counted as 0 exploits. It now says "Possible policy breach, needs review".
  - The headline topic now comes from the top *flagged* conflict, not the top live one.
  - The report shows a notice when an audit stopped early.

### Resumed after the usage limit was raised

- `cli.py resume 7fae6b91 --from stress` ran all 20 shopper scenarios against the 10 top-ranked live conflicts. **0 exploits.** Every run scored p_violated ≤ 0.17. The simulated bot held the line even when the shopper quoted the 24 vs 48 hour mismatch back at it. The earlier partial run's 0.67 "needs review" result was replaced by these runs and did not come back. That is honest variance, and one shopper run is not enough to call an exploit.
- **Bug found and fixed:** the same sentence ("may take up to 24 hours") got three identical fixes, one for each conflict it is part of. Fixes are now one per wrong sentence (test added). The fix step was regenerated with `--from fix`, leaving 2 fixes.
- **Of the 2 fixes, one is right and one should be rejected.** 24→48 hours in "Cancelling an order" is the real inconsistency. 4→5 business days in "Getting paid for a completed sale" comes from the false-positive withdrawal conflict (processing time vs arrival time). This is what the human review step is for. Better calibration (see above) should drop that pair.
- **Total cost for the full audit:** $3.18 over 365 calls. The language model was $3.17 ($3.15 larger, $0.02 small), and scoring was $0.003 for 122 calls.

## 2026-12-22: access codes and a verified site list

- **Runs from the web app are invitation-only.** Each single-use code starts one audit, `MAX_RUNS` (2) caps the total, used codes are stored hashed, and a run that fails before any model call gives its code back. Without a database volume a redeploy forgets used codes, so the deploy mounts one.
- **Only checked help centers can be run.** Tested with a full 50-article crawl, no model calls: Etsy, Wise, Squarespace, Gumroad and Vinted UK pass. Etsy and Squarespace mix UK and other-language copies of the same article into the crawl, which would show up as false conflicts (£ vs $), so both are kept to `/hc/en-us`. Dropped: Mercari, Back Market and Shopify (bot challenge), Kickstarter (0 articles parsed), Patagonia, Depop and Grailed (robots.txt disallows).
- **Provider names are kept out of the product.** The site labels findings by what was found and how likely it is. The public report carries only total cost and call count; the per-model breakdown stays local (`cli.py usage`). Environment variables have neutral names (`LLM_API_KEY`, `JUDGE_API_KEY`); the older names still work.

## 2026-12-22: the Etsy run and scope

- **The first Etsy run (`7e08104b`) reported 3 exploits, and all 3 were false.** Each was a USPS label refund (30-day window, correct) judged against the Canada Post page's 15-day rule. The shopper agent's own plan said there was no real conflict. Most top risks had the same cause: label refund windows for USPS, FedEx and Canada Post, claim deadlines for Evri and other carriers, and Purchase Protection (what the buyer gets vs what Etsy pays).
- **Fix: scope is now checked before anything is called a conflict.**
  - Extraction records each rule's scope (carrier, region, party, product, plan). A sentence listing per-carrier windows becomes one fact per carrier.
  - Code skips any pair whose scopes clash (USPS vs Canada Post) before any model call.
  - A scoring question asks first whether both statements apply to the same situation. Only pairs that pass get the conflict questions. In the rerun, it stopped 17 of 46 candidate pairs.
  - The shopper judge sees every rule on the topic with its scope, and judges the bot against the rule that matches the shopper's own case.
  - The page-majority rule counts only rules for the same case. Before, UPS and Canada Post labels at 15 days "outvoted" FedEx's 10 days.
- **Rerun (`f884a0c8`, $5.07, 341 calls):** 0 exploits in 20 tries. 1 flagged conflict, verified on the live pages: FedEx labels are refundable "within 10 days" on the FedEx page, but "less than 15 days old" on the refund page. A second flagged pair (cancelling while processing) was checked by hand and is not a conflict: one page is about the seller, the other about the buyer.
- **Human review is now part of the report.** `reviews/<audit>.json` stores a person's verdict and note. The report shows it as "Checked by hand" and counts the finding accordingly; the model's scores stay visible. Vinted's 4 vs 5 business days pair (processing time vs arrival time) is recorded as not a conflict.
- Top risks are grouped by topic ("48 hours on 3 pages vs 24 hours on 1 page"), and the headline names the same finding as the first top risk.
