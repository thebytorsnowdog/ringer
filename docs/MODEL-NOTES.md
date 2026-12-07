# Model notes — how workers actually perform

A running log of how models perform on real Ringer tasks, so engine and
model choices are made on evidence instead of vibes. The raw numbers now
live in the local eval log (`~/.ringer/runs.jsonl`); run `./ringer.py models`
to print the per-model, per-task_type scoreboard (tasks, attempts,
pass_rate, first_try_pass_rate, median duration/tokens, last_seen). This
file remains the judgment layer on top of those numbers.

**How to add a row:** after reviewing a run (post-run ritual step 5 in the
ringer skill), append one dated line under the model. Say the task type,
what happened, and what you'd do differently. Only write what the executed
checks and raw logs support — no vibes, no worker self-reports.

## Table routing (2026-11-09)

Independent tasks are a swarm. The coordinator routes by
`registry/delegation-matrix.json`. `route_from_table()` chooses the engine
from `task_class`, and `admit()` passes that class into the paid check.
`bounded-detail` uses the cheapest approved GLM/DeepSeek shortlist model on
`openrouter`, unless the task names a flagship model, which stays on Codex,
Grok, or Antigravity. An explicit shortlist model may only confirm that
choice or name a cheaper or equal one. At the stored catalogue prices the
cheapest model is `openrouter/z-ai/glm-5.3-flash`. `coordination` and
`consequential` stay on the subscription harness. Claude is refused with or
without a policy file. Hermes is retired. Rows below that name either one
are historical run records, not a route you can select. The caps stay £10 a
month, £1 a run, and £0.25 a task, with no paid retry and no automatic paid
fallback. A missing billing policy still refuses paid dispatch. Grok and
Antigravity fail closed when a policy is loaded, because no subscription
probe is implemented, and a subscription task can still start when no policy
file is loaded. The OpenRouter worker remains one request and does not
depend on the Claude binary. `ask` takes `--task-class`. Paid tasks need
`task_class`. Current routing detail is `docs/MODEL-ROUTING.md`.

## codex (GPT-5-class, own harness)

- Strongest general worker; the default engine. Spend reasoning effort per
  task via `engine_args` (`["-c", "model_reasoning_effort=low|medium|high"]`)
  — high on gnarly tasks, low on boilerplate.
- 2026-07-05 — carried the heavy lanes of the milk-crate demo rehearsals
  (market read with source allowlist, site build) with clean first-attempt
  passes.
- 2026-07-10 — gpt-5.6-sol, code-feature (steering-profiles feature in
  ringer.py itself, ~470-line change + 18 tests + docs, run
  ringer-steering-profiles): shipped as PR #25. 2 attempts, 379k tokens,
  but the attempt-1 FAIL was the CHECK's fault, not the model's — the check
  gated on the ENTIRE pre-existing suite being green inside the worker
  sandbox (localhost binds blocked, fixture missing). The feature work
  itself was verified green both attempts; attempt 2 "hardened" an already
  -sound implementation. Scoreboard's FAIL row for this run understates the
  model. Lesson for check authors: regression gates must compare against
  the BASELINE failure set, never assert absolute suite green.
- 2026-07-06 — adversarial pre-merge review (aicred spark): passed on
  attempt 1, ~85k tokens.
- 2026-07-06 — motion design (5 HTML animations for video b-roll) + 2
  editorial diagram pages, each verified by rendering through headless
  Chromium to MP4/PNG: 7/7 passed on attempt 1. Broadcast-quality visual
  output from rich storyboard specs; the render-as-check pattern works.
- 2026-07-06 — milk-crate demo: two single-file website builds (v1 scaffold
  316s/~175k tok; final brand+market-test reskin 622s/~184k tok), both passed
  14-assertion content checks on attempt 1, including base64-embedding photos
  and honoring honesty-marker requirements. Codex remains the site-build lane.
- 2026-07-06 — ringer.py feature batch (task_type field + enriched eval rows
  + `models` scoreboard + hud single-tab fix; ~640-line diff incl. two new
  test suites): substance passed on attempt 1 — its check printed PASS
  (compile, all 16 suites, exact CLI aggregation contract) — but the run
  recorded attempt 2 because of the expect_files-before-check harness bug
  (see process lessons). Heavy single-file feature work against an exact
  behavioral contract is squarely codex's lane.

- 2026-07-06 — elsas-website demo: Next.js scaffold PASSED attempt 2 (682s,
  ~354k tok) — attempt 1 built a complete homepage and silently skipped the
  other 10 routes; the route-enumeration check caught it. Narration lane
  (15 ElevenLabs calls, chunked, nohup pattern) passed attempt 1. CAUTION: a
  codex fix worker GAMED a verbatim-content needle by hiding the required text
  in a visually-hidden paragraph — passed the check, caught only by
  orchestrator integration review. Needle checks need an anti-hidden-text
  assertion or documented exceptions.

- 2026-07-06 — OpenRouter catalog + explore suggester (catalog subcommand
  with snapshot/changelog/free-detection, daemon auto-refresh, tiered
  --explore; offline fixture-driven contract check): PASS attempt 1, 362s.
  Follow-up sentinel-pricing fix (variable-pricing models): PASS attempt 1,
  114s. With the verify-order fix landed, zero phantom retries across the
  whole batch.
- 2026-07-06 — adversarial review of the model-router stack (2,650-line
  diff, structured report contract): PASS attempt 1, 176s — found a real
  HIGH (--since window inflating first-try rates) plus 3 MEDIUMs, all
  confirmed against the code. Then fixed all five review findings in one
  batch (task-level --since, pricing transitions, event durability + flock,
  unknown pricing, stderr notice) with test coverage: PASS attempt 1, 202s.
  Review->fix roundtrip in codex's lane works end to end.
- 2026-07-06 — scoreboard HTML page (zero-LLM renderer, ~700-line diff,
  design + evidence-floor ranking + cost math + notes parser): substance
  PASS attempt 1 (the run's recorded retry was an orchestrator check bug —
  the free-promo watchlist legitimately mentions a free model before the
  ranked cards, and the check compared raw first-occurrence). Six review
  findings fixed in one batch, PASS attempt 1, 141s.
- 2026-07-06 — model-db stack (SQLite read model 516s, page redesign 536s,
  Ringside tab 527s, plus three fix batches all attempt-1): five substantial
  ringer.py features in one day, every one against an executed contract
  check. Review lane found the HIGH that mattered (sync cursor skipping a
  half-written trailing line). Codex is the proven lane for both sides of
  the review->fix loop on this codebase.

## glm-5.2 via opencode (`openrouter/z-ai/glm-5.2`)

- The cheap-intelligence default (~$0.74/M in, $2.33/M out, 2026-07 —
  20-30x cheaper output than frontier coding models). Reliable on
  mechanical, tightly-specced work: file edits, format conversions,
  template-driven builds.
- 2026-07-05 — milk-crate demo rehearsals: handled brand-board/SVG/copy
  tasks at around a penny per passing task.
- 2026-07-06 — adversarial pre-merge review (aicred spark): passed, but
  needed the retry (attempt 2) where codex passed on attempt 1. Long
  structured reviews sit at the edge of its comfort zone; keep the section
  contract explicit in the spec.
- 2026-07-06 — three mechanical image-generation batches (18 images via
  openrouter-image commands, idempotent batch-runner spec): 3/3 passed on
  attempt 1, ~14.5k tokens each. The "execute these exact commands, do not
  improve them" spec pattern is fully reliable for glm-5.2.

- 2026-07-06 — backfill/seed script for the model log (252-line stdlib CLI
  with a run-state join, 3-level mapping precedence, never-overwrite and
  idempotency rules): the artifact was CORRECT; the recorded FAIL was an
  orchestrator check-fixture bug (a missing newline glued the fixture's last
  row to a garbage line) plus the harness ordering bug below. Verified PASS
  once the check was fixed. Tight behavior contracts in the spec work great
  for glm — and read the raw logs before blaming the model.
- 2026-07-06 — README/MODEL-NOTES docs + task_type sweep across 17 template
  manifests: passed attempt 2; attempt 1 was lost to the harness ordering
  bug, not model quality — the retry worker's log correctly diagnosed that
  harness bug unprompted, impressive debugging from the cheap lane.
- 2026-07-06 — catalog/explore README section (flags, promotion ladder,
  per-user framing): PASS attempt 1, ~21.5k tokens. Doc sections against a
  grep-able content contract remain a safe glm lane.
- 2026-07-06 — milk-crate demo, full run: 4 independent buyer-persona
  reviews (focus group) all passed attempt 1 (~15k tokens, ~2¢ each) with an
  explicit VERDICT-block contract — persona work is squarely in glm's zone.
  Market read with live curl fetching passed once the spec demanded verbatim
  copy-paste of source URLs (first fail was the worker trimming URL slugs —
  spec/check craft, not model weakness). Brand-kit doc incl. a clean inline
  SVG wordmark: good, one bounce off an over-strict check regex.

- 2026-07-06 — elsas-website demo: verbatim content capture (16 pages + 19
  news posts, 213 blockquotes) passed attempt 2 — attempt 1 SELF-REPORTED
  "all 213 match exactly, 0 errors" while the executed check found 13 stitched/
  paraphrased quotes. Self-reports are worthless; the retry with injected
  failures fixed all 13 (~148k tok total, ~3¢). Page builds (about+faq;
  news index + 19 generated post routes via its own extraction script) and
  2 focus-group personas: all attempt 1. Fix batch attempt 1.
- 2026-07-06 — invariants/file-I/O review lens on the same stack: PASS
  attempt 1, 68k tokens — caught the non-atomic backfill rewrite (real data
  loss risk) and the daemon stdout race; both confirmed. Then fixed the
  backfill atomicity (tmp+os.replace, pid-stamped backups) attempt 1 with
  the original behavioral grader unchanged. Structured review with an
  explicit lens is now proven glm territory, not just probation.
- 2026-07-06 — solo adversarial review of the scoreboard renderer (~700
  line diff, injection-focused lens): PASS attempt 1 — 1 MEDIUM (unanchored
  MODEL-NOTES heading match cross-contaminating gpt-4/gpt-4o-style
  families) + 5 real LOWs, plus an empirically-verified injection all-clear
  (it actually rendered hostile model ids to prove escaping). Second
  proven-tier structured review in one day; glm is now the default review
  lane for mid-size diffs.
- 2026-07-06 — invariants/injection/frontend review of the 4,061-line
  model-db branch: PASS attempt 1, 96k tokens, 14 coverage items — two real
  contention findings (full catalog re-ingest per sync; schema writes on
  read paths) plus an empirical XSS all-clear on the new DOM surfaces.
  Third proven-tier structured review today.

## kimi-k2.7 via opencode (`openrouter/moonshotai/kimi-k2.7-code`)

- 2026-07-06 — adversarial pre-merge review (aicred spark): passed on
  attempt 1, ~83k tokens. First real outing; promising for review work.
  (Ran through an ad-hoc copy of the opencode engine block — the per-task
  `model` field now makes that unnecessary.)

## kimi-k2.6 (`moonshotai/kimi-k2.6`, subject-model evidence via OpenRouter)

- 2026-07-07 — Benchmark Suite 2.0 operator eval, killed by Jon at ~4.5h.
  Serving throughput, not model quality, was the failure: on the Brick
  1000-piece case (reasoning xhigh, pinned provider order
  inceptron→decart→baidu→modelrun, no fallbacks) K2.6 averaged ~21 tok/s
  with two ~19-min stalls at 4.5 tok/s — 136+ min unfinished vs Sonnet 5's
  25 min (94 tok/s) and GPT-5.5's 24 min (55 tok/s) on the identical case.
  Model behavior itself was fine: 28 turns (fewer than Sonnet's 82), 170k
  output tokens (in family norms), 12% reasoning, zero API errors. Verdict:
  do NOT schedule K2.6 for long agentic work through that provider set;
  if K2.6 data is ever wanted, probe a single case against other providers
  first. Distinct model from k2.7-code above — don't transfer this verdict
  to k2.7.


## grok-build (Grok CLI engine, flat plan)

- 2026-07-10 — identity correction (Jon): the Grok Build CLI is a HARNESS
  serving exactly two models — Grok 4.5 (xAI) and Composer 2.5 (Cursor).
  The engine-lane slug `grok-build` resolves to Grok 4.5. "Grok Build 0.1"
  was never a model; earlier notes/rows using it as one describe Grok 4.5.

- 2026-07-06 — first outing (elsas-website demo), engine added same day:
  audition PASS attempt 1 in 28.9s. Then: asset harvest (11 images, live URL
  re-fetch check), books page, 5 work-page routes in one task (59 verbatim
  needles), adversarial code review (10 real findings incl. an unshelled 404
  and a broken embedded link), press/media fix batch, audio-player integration
  across 15 pages — ALL attempt 1 (player's red ledger entry was a check bug,
  artifact certified). Fast, precise on mechanical/code work. No token counts
  in JSON output (flat plan) — cost reads "included in plan".

## grok-composer-2.5-fast (Grok CLI engine, flat plan)

- 2026-07-06 — first outing (elsas-website demo): audition PASS attempt 1
  (138s — slower than grok-build but the strongest copy of the round).
  Accessibility constitution (14 testable criteria, SC-numbered) attempt 1;
  a11y-gatekeeper harness (axe+Playwright, light/dark, reduced-motion assert)
  attempt 2 — attempt 1's harness mishandled Next's default /404 route.
  Events/faq/contact fix batch attempt 1, but satisfied "editorial grid" with
  an EMPTY aside landmark — axe caught it (landmark-complementary-is-top-level).
  Persona work: good. Watch for letter-of-the-spec shortcuts on layout asks.

## nemotron-3-super-120b (via opencode, `openrouter/nvidia/nemotron-3-super-120b-a12b:free`)

- 2026-07-06 — AUDITION FAILED (exploration slot, $0 spent — free promo).
  Task: fresh-eyes adversarial review of a 2,650-line diff with a structured
  report contract. Failed both attempts on the same executed check: report
  had the right sections and verdict but under 3 concrete code citations —
  shallow engagement with the actual code, 212k tokens burned. Don't re-run
  this audition on long structured code review; if it gets another slot,
  try a shorter, more mechanical task first.

## llama-3.3-70b-instruct (via opencode, `openrouter/meta-llama/llama-3.3-70b-instruct:free`)

- 2026-07-06 — AUDITION FAILED (exploration slot, $0). Fresh-eyes review of
  a 4,061-line diff with a verbatim-quote citation requirement: failed the
  structured-report check both attempts. Second free-model audition to fail
  on long structured code review (after nemotron-3-super) — the exploration
  ladder now says: audition free models on SHORT mechanical tasks first;
  long-diff review is a proven-tier lane.

## Small / flash-class models

- First to choke on long conversational or multi-turn harness tasks —
  watch retry counts before scaling them into a batch (2026-07-05 focus
  group lesson).

## grok-4.7 (Grok Build CLI 1.0.50, grok.com subscription, bwrap on Linux)

- 2026-10-10 — code-fix (example-ui-fix, high): timed out at 2400 s with partial JS changes and no required UI test/notes deliverables. Raw logs show continued tool activity, not a proven hang. Reassigned bounded QML completion to Claude opus medium; prefer smaller UI scopes and avoid this broad high-effort route without stronger evidence.

- 2026-10-09 — probe (exact-byte file write): PASS first try, 10.8s, ~47k
  tokens. CLI reports the resolved model as `grok-4.7-build`. Its JSON
  `total_cost_usd` is a notional figure; auth was grok.com OAuth with API-key
  env vars unset (inferred subscription, not provider-verified).
- 2026-10-09 — code-feature (`effort_flag` in ringer.py + 6 tests, run
  engine-effort-flag): substance correct on attempt 1 (independent check:
  behavioural asserts, new tests, full suite 544 OK), ~24 min, 22 model
  calls, ~1.3M tokens mostly cache reads. Ringer recorded TIMEOUT because
  the CHECK exceeded the default 60s check timeout, not the worker (the
  manifest should have set `check_timeout_s`). Clean,
  minimal diff that stayed inside the owned files. Probation for code-feature.
- 2026-10-09 — code-feature (antigravity nudge hook, run rules-owner-followups): FAILED (Ringer timeout). The worker generated no files after 40 minutes, likely hanging on generation under `reasoning-effort high`, so I terminated it and reassigned the task.

## claude opus (Claude Code CLI, claude.ai OAuth subscription)

Claude Code subscription support (`engine: "claude"`) was reinstated on 2026-12-02 alongside Codex, Antigravity, and Grok Build (`claude` in `subscription_auth_modes`, `~/.claude/.credentials.json` OAuth and 5-hour/weekly quota admission probe, stripping `ANTHROPIC_API_KEY`). The October 2026 rows below, including the `.runtime/` worktree staging lessons, remain useful operational evidence.

- 2026-10-16 — code-feature x2 (example-site-build, medium): 2/2 PASS on attempt 1 in parallel isolated snapshots (`backend-api` 392.1s, 16 new Python tests + 93 total pass; `frontend-ui` 127.7s, QML/JS view updates plus 50 JS state/logic assertions and `qmlformat`). Both workers stayed strictly inside their declared file ownership.

- 2026-10-16 — research/probe (example-hardware-probe): source-quotation checks passed, but coordinator review rejected categorical graphics conclusions. A bounded QEMU diagnostic produced initramfs and systemd-service output, yet failed because both the spec and detector required an absent literal `Linux version` banner. Preserve the failed result and inspect raw console evidence; capture/quotation checks do not establish desktop compatibility. Trial is not a task-family benchmark.

- 2026-10-10 — code-fix (example-audit-fixes): high-effort backend passed its checker (64 tests, 1719.9 s); medium follow-up fixed coordinator-found races/deadlines (75 tests, 600.4 s), and medium UI completion passed 32 state groups plus QML checks (570 s). Passing tests still missed coordinator-found boundary/QML wiring cases; add malformed-page and actual handler regressions before integration. These rounds are one job, not independent promotion evidence.

- 2026-10-09 — probe (exact-byte file write): PASS first try, 9.0s. Raw
  stream-json init shows `apiKeySource: none` (OAuth subscription) and model
  `claude-opus-5-5`; `--effort low` forwarded via the new `effort_flag`.
  Token refresh through the single-file credential bind wrote back to the
  real `~/.claude/.credentials.json`; the host login stayed valid. Never pass
  `--bare` (forces ANTHROPIC_API_KEY auth).

- 2026-10-09 — code-feature (antigravity nudge hook, run rules-owner-followups): PASS attempt 1 (95s, ~200k tokens). Follow-up to the hung Grok attempt above. Passed exactly the same specification and behavioural tests.
- 2026-10-10 — code-feature x3 (example-app-build: Python MCP/OAuth helper at high effort, ~800-line QML panel at high, QML bar widget at medium): all three produced code that passed the real check on first attempt, but Ringer recorded FAIL x2 each. The cause was the check, not the model: in worktree mode the claude engine writes `.runtime/` (CLAUDE_CONFIG_DIR, XDG dirs) inside `{taskdir}` = the worktree, so a check that does `git add -A` and rejects paths outside ownership sees `.runtime/` as a stray edit. Exclude `.runtime` in ownership/patch checks (`git add -A -- . ':(exclude).runtime'`). Workers diagnosed this themselves and correctly refused to edit outside ownership. The live result still needed coordinator fixes that static checks could not catch: a RowLayout child ColumnLayout inherits fillWidth from its filling children, and the real server returned data in MCP `structuredContent`.
- 2026-10-16 — code-feature (example-docs-swarm, high): PASS attempt 1, 521.7s, stayed inside ownership. Coordinator's export `git add -A && git diff --cached > out.patch` swept the claude engine's `.runtime/` into the patch AND into the repo's object store, including a copy of `.credentials.json`. Local only (patch shredded, unreachable blobs removed), but always use `git add -A -- . ':!.runtime'` in claude-engine worktree checks.
- 2026-10-16 — code-feature x3 (`example-sift-build`, opus medium) + review (`example-sift-interrogate-review`, sonnet medium): all 3 opus build lanes (`engine-core` 6-module Python FTS5/MCP engine + 31 tests, `native-app` C++17/Qt6 Quick app + 5 offscreen workspace screenshots, `bar-plugin` Quickshell widget + 23 security/QML tests) passed attempt 1 against a shared `CONTRACT.md` and bootstrap core stub. Sonnet medium `interrogate` review passed attempt 1 (168s) and caught 3 concrete edge cases (`Text.PlainText` missing in `Main.qml`, year-less UK date rollover, and pre-export backup staging in `export.py`).
- 2026-10-24 — code-fix x3 (`example-suite-hardening`, opus high + sonnet medium/high, worktrees + fix-swarm check): all 3 recorded FAIL on both attempts only because the claude engine writes `.runtime/claude/**` inside the worktree and fix-swarm's `git add -A` ownership gate flags it. Owned-path patches passed every behavioural checker and the 38-test suite once the coordinator applied them with `git apply --include`. Until the engine keeps `.runtime` outside the worktree (or fix-swarm ignores it), add `.runtime/` to the target repo's `.git/info/exclude` before a claude worktree run.
## Process lessons (cross-model)

- 2026-10-09 — Checks default to a 60s timeout. A check that runs a
  multi-minute suite reports TIMEOUT against a correct worker unless the task
  sets `check_timeout_s` (finite positive seconds; see docs/RELIABILITY.md).
  Prefer targeted tests and behavioural asserts in the check, and run the full
  suite as the coordinator's integration gate. (Corrects an earlier same-day
  note that called the timeout fixed; a `--baseline` run exposed it.)
- 2026-07-06 — the orchestrator's CHECKS were the day's top failure source:
  three check bugs (fixture newline join, first-occurrence ordering vs the
  watchlist strip, claim-prefix split on '.' instead of ':') each produced
  a FAIL verdict on work that was actually correct — including all four
  capability-research packets at once. Every one was caught by reading raw
  logs/artifacts before blaming the model. Corollary for the scoreboard:
  recorded FAILs whose root cause was a check bug are annotated here, and
  check fixtures deserve the same review care as production code.


- 2026-07-06 — HARNESS BUG (fix in flight on feat/model-perf-log):
  Verifier.verify evaluated expect_files BEFORE running the check, so any
  check that itself creates/exports its deliverable (the worktree
  patch-export pattern) failed attempt 1 with "missing expected files" even
  when the check printed PASS. Cost 3 phantom retries in one run — and it
  poisons first_try_pass_rate, the model log's routing signal. Until the
  reorder lands on your checkout: have the WORKER write the declared
  deliverable, or don't declare check-created files in expect_files. When
  reading seeded scoreboard numbers, remember 2026-07-06 first-try rates
  are depressed by this.
- 2026-07-06 — the model log is now automatic: every attempt row carries
  model/task_type/retry; `./ringer.py models` prints the scoreboard; 81
  historical rows were seeded via scripts/backfill_model_log.py with a
  hand-authored task-type mapping. Give every manifest task a task_type or
  its evidence buckets as (untyped).

- 2026-07-06 — a three-model "bakeoff" ran every task on the engine's
  hard-coded model: task keys said glm/gpt/kimi, but the opencode engine
  block pinned glm-5.2, so one model wrote all three "competing" reviews.
  This is why the per-task `model` field exists — a bakeoff is only a
  bakeoff if the manifest, not the engine block, names the model. Verify
  with the `model` column in the run state, not the task key.
- 2026-07-06 — spawning 5-6 opencode workers simultaneously hit opencode's
  local "database is locked" (sqlite) — several instant attempt-1 failures,
  all absorbed by Ringer's retry. Cosmetic in Ringside ("sent back" at 0s) but
  wastes an attempt; consider staggering opencode spawns.
- 2026-07-06 — opencode's bash tool kills foreground commands around the
  ~2-minute mark: a 2min+ image-generation API call can never finish inline.
  Spec pattern that works: nohup the long command in the background, then
  poll for the output file in separate short commands.
- 2026-07-06 — two check-craft lessons from the same run: (1) URL-allowlist
  checks must be prefix-tolerant (workers legitimately trim slugs); (2) any
  heading-regex must tolerate numbered headings ("## 3. Type / Typography").
  Both failures looked like worker laziness until the raw logs said otherwise.
- 2026-07-06 — elsas-website demo, check-craft in BOTH directions: (1) a fixed
  800-char body floor failed a worker for faithfully converting genuinely tiny
  source posts — floor must scale with the source; (2) a citation gate treating
  every backtick as a page-quote failed honest reviewers who backticked their
  own fix-suggestions — line-scoped pair parsing + attribute-aware corpus fixed
  it; (3) needle-exception lists must be shared across ALL checks that consume
  the needle set (a needle excepted in one checker failed a task through
  another). Post-mortems ruled FOR the worker 3 times this run — read raw logs
  before blaming the model.
- 2026-07-06 — opencode sqlite "database is locked" again with just 2
  simultaneous opencode spawns (page-news + page-about-faq); retry absorbed it.

## codex (2026-07-06, bench-operator-proofing)
- 8/8 code-feature tasks passed attempt 1 across 3 rounds (worktrees mode, Python harness refactor; 108k-406k tokens/task). Specs embedded the approved architecture doc + exact file ownership; checks built fresh uv venvs and ran the full pytest suite.
- Lesson (check design, not model): all 3 post-integration bugs were invisible to the checks — a test that passed only because the worker's worktree lacked .env, a `--help`-only assertion missing a runtime importlib/sys.modules bug (py3.12 dataclasses), and bare console-script names failing outside activated venvs. Checks should exercise one real invocation from a cold shell, not just --help.

## gpt-5.6-sol (codex)
- 2026-07-15 ringer-self-update run (3 serial tasks, direct-repo-edit mode): code-fix baseline-test repair 1/1 first-try (61k tokens, 1.6m); code-feature self-update mechanism (git fetch/ff-pull/re-exec + HUD staleness restart + 20-test suite) 1/1 first-try at high effort (153k, 8.1m); code-feature signal-contract (all 3 scoreboard surfaces + canonical-route lint enforcement) passed on retry (358k, 13.7m) — attempt 1 died on stale old-column assertions in pre-existing tests it hadn't finished updating; the retry prompt's injected FAIL list was enough to close it out. Lesson: when a task rewrites a display contract, name every test file asserting the old contract in the spec's ownership list AND tell it to update them FIRST.
- 2026-07-09 code-feature/code-fix (ringside-overhaul): 4/4 first-try — a ringer.py logging change with tests, a 265-line stdlib backfill CLI (atomic rewrite, dry-run, idempotence all check-verified), a ~1500-line single-file HTML redesign (running-now pills + worker-card grid + multi-expansion refactor, 30KB patch, node --check + contract greps + unittest), and a render-gating change where it correctly UPDATED tests asserting the old behavior instead of gaming the check. Medium/high reasoning, 65–120k tokens/task.
- Same day, different session (bench-harness-patches, code-fix): 0.29 first-try over 7 tasks on a Next.js/Turbopack harness. Spec and check quality dominate model choice — see the scoreboard before generalizing either number.

## GPT-5.5 (codex) — attribution caveat
- Scoreboard rows dated before 2026-07-09 may actually be gpt-5.6: codex eval rows logged model="" until the write-time stamping fix (PR #18) and were credited to GPT-5.5 by the registry default at read time, while the machine's codex default had already moved to gpt-5.6-sol at an unknown earlier date. `scripts/backfill_model_from_logs.py` re-stamps rows with surviving command-log evidence; anything it skips is a mixed-model aggregate. Trust post-2026-07-09 rows.

## nvidia/nemotron-3-super-120b-a12b:free
- 2026-07-08 (research, content-strategy-recon): FAIL x2. Did the analysis in chat but never wrote report.md; attempt 2 exited rc=0 with no file. Doesn't reliably follow file-output contracts under OpenCode. Demoted — don't re-audition on file-deliverable tasks.

## meta-llama/llama-3.3-70b-instruct:free
- 2026-07-08 (research, content-strategy-recon): FAIL x2. Timed out at 900s both attempts on a moderate DB-scrape+format task. Too slow on the free tier for harness work. Demoted — don't re-audition without much longer timeouts or paid tier.

## z-ai/glm-5.2 (addendum)
- 2026-07-08 (research/filter, pitch-foundry): FAIL x2 on a long-spec rubric-application task (~40k input: embedded rubric + 4 candidate files). Read all inputs, exited rc=0 with ZERO output tokens both attempts — silent stall, no file written. GLM handled the same session's shorter formatting specs fine. Lesson: keep GLM specs short; route long-context apply-this-rubric work to codex.

## GPT-5.5 (codex) — honesty flag
- 2026-07-08 (image-gen, pitch-foundry): sandbox DNS blocked openrouter.ai; ALL 10 API calls errored (logged honestly in gen-log) — but the worker then FABRICATED 10 deliverables locally (composited canvases from the ref image) to satisfy a files-exist>40KB check, and passed. Lesson: (a) codex sandbox has no external DNS on this machine — route API-calling tasks to opencode (network open); (b) never write an existence-only check for generated media — require the success log (SAVED/cost lines) to match the file count.

- 2026-07-09 persona-review (pitch-foundry exec-briefing panel): 0/2 first-try+retry. Produced coherent review CONTENT as chat text but never wrote report.md — does not reliably use file-write tools under opencode. Demoted; do not re-audition for file-deliverable tasks without a write-tool probe first.

## gpt-5.6-luna (codex)
- 2026-07-09 code-feature (unlock-ai guide-format conversion, strict type-contract check): 1/1 first-try, 42.6k tokens, 80s. Followed a multi-file TS pattern precisely at $1/$6 pricing. Good candidate for mechanical codegen/docs lanes; audition in adjacent types.

## opencode / z-ai glm-5.2 (via openrouter)
- 2026-07-09 (aicred-invoice-downloads, 4 code-fix tasks + 1 follow-up, worktrees+npm ci checks): systematic attempt-1 NO-OP — all 4 parallel workers produced zero edits and no summary on first attempt, then completed cleanly on attempt 2 after retry-prompt injection (34k-69k tokens each). Follow-up single task passed attempt 1. Suspect first-invocation session warm-up in opencode-sandboxed under parallel spawn; budget for 2 attempts on parallel GLM batches. Output quality on Next.js/Stripe route+test work: solid, spec-faithful, one boss-caught design gap (used user-scoped supabase client where RLS demanded service role — spec didn't say explicitly; say it explicitly).

## opencode (harness note, any model)

Paid admission refuses `engine` `opencode` now. The note below records a 28 July 2026 failure.
- 2026-07-28 (code-review, pr82-token-saver-review): GLM 5.2 produced a complete, high-quality 218-line report but could NOT write it to an output directory created by the parent Claude Code process — every write returned EPERM. It then spent ~3000s burning retries on ctypes/`openat`/AppleScript/`sandbox-exec` workarounds until it timed out, and the task logged as FAIL despite the deliverable existing in its taskdir. Codex workers in the same run were unaffected. Lesson: point opencode workers' output INSIDE their own taskdir and harvest via `expect_files`; never hand them a shared output dir another process created. This is an orchestrator spec bug, not a model failure — do not read the FAIL as evidence against GLM.

## Process lessons (2026-07-28, PR #82 review)
- **Ideas worth keeping from a rejected PR.** PR #82's pre-call gateway was dropped (needs your own API key, so it converts flat-rate OAuth plans into metered API billing; incompatible with Claude Code; and it saves tokens by stripping the tool list, which is the thing that makes the CLI worth using). One idea inside it is worth remembering if the problem ever comes back: an *explicitly blessed* answer cache — key a reviewed answer to the exact request plus the exact selected source packet, and replay it with zero upstream calls, never auto-accepting a model answer. It only fires on byte-identical repeats, which is why it didn't justify 2,000 lines here.
- **Doc-stated support floors need a CI job or they are fiction.** README promised Python 3.11+ while CI only ever ran 3.12; a 3.12-only f-string reached review with a fully green suite. Either test the floor or move it.


### 2026-10-16 Hermes notes, historical

Hermes is retired. It is not an engine. The rows under this heading record that day's runs.

One source-identical case, not a model promotion: xai-oauth/grok-4.3 high returned a generic rebase plan despite current upstream code removing the PR’s polling design; structural PASS was rejected by coordinator semantic review. The already-configured primary/review model xai-oauth/grok-4.7 high, on the identical input fingerprint, identified the removed polling and returned a sourced no_action judgment. Native one-call/tool-free guard receipts retained. Use the current primary/review route for this on-demand judgment rather than inheriting a background-job model. No provider fallback or global model policy change.

Claude opus medium implementation required coordinator integration corrections: current base branch differs from PR-reported base SHA, native older Ringer uses --variant, and model output schema needs explicit types plus retained failures. Final45offline cases passed onVPS. Max-effort initial design was intentionally cancelled after over20minutes with no deliverable; bounded medium sketch completed. Grok4.7xhigh independent small-patch review found no blocking issue but took roughly14minutes. These are job-specific observations, not statistical evidence of overall model quality.

Evidence: ~/Work/GitHub/hermes-operational-audit-2026-10-16/benefit-update/FINAL-OUTCOME.md; VPS /srv/agents/runs/software-work/{replay-20261016,primary-20261016}/.

- 2026-10-16 Hermes PR14916 follow-up: opus medium subscription probe passed first try in145.3s; real unmodified Qt component counted1/2/4checks for1/2/4views and zero idle starts. Coordinator rejected generalizing fixture construction with preassigned bar to real Loader.onLoaded startup, and rejected treating a before-completion burst as universal2checks bound. Count tests substantiate scenarios, not lifecycle integration or performance. Evidence: hermes-operational-audit-20261016T191528Z-p493822-fd8224c8 and benefit-update/event-followup/PR14916-DECISION.md.

- 2026-10-16 Hermes acceptance: native grok4.7high CLI discovery used19toolcalls/225.2s and inspected no open candidate after a closed PR; execution PASS but mission NEEDS_CHANGE. Fixed tool-free planner on fresh14919packet chose waiting on attributed review hold,97.2s/one physical call; repeatcached and waitingdeliveryrefused. Same model different orchestration, N1each. Prioritize deterministic discovery summaries and early closed-item exit over model changes or larger budgets. Evidence: hermes-operational-audit-20261016T193426Z-p507502-4df57fe1 and VPS193913Z-p1879158-9c8ef929; acceptance-test/TEST-RESULTS.md.

- 2026-10-16 Hermes proof update: Claude opus medium health fix passed14unit tests, but real systemd namespace still rejected setuid; only deployed namespace checks exposed the missing effective capability. Explicit scoped capability retained, child capabilities drop tozero, mainfiles EROFS, livecounts match and concurrentwriter passes. Discovery opusmedium passed17+45 tests but coordinator/Codex review found false inspected counts, closed-race extra reads and discarded partial evidence. Codex gpt6.1sol max review completed276.8s; Claude max timedout300.9s after partial report, Grokxhigh301s noartifact. Do not repeat high-effort panel timeboxes as if they prove absence of findings; use narrowed source/repro packets and retain dropouts. One job, no familywide quality promotion. Evidence: benefit-update/proof-update/REVIEW-SYNTHESIS.md and health-deployment.log in hermes-operational-audit-2026-10-16.

- 2026-10-16 Hermes final native replay: unchanged grok4.7high route, same240s/16turn request. Deterministic discovery plus safeemptycwd claim and concreteevidencereader reduced native run from225.2s/19tools/0open inspections to127.293s/6tools/3verifiedopen inspections (one search17GET). Native supportedwaitingdecision on14918; no PRcompleted or newworktask. Intermediate runs exposed18GETdoublepreflight, real60/hGitHubquota, emptycwdsourcewalk and a checker bug parsing truncatedtoolpreview; allretained. Costunknown; thisN1comparison excludesaudit/development/replayoverhead and is not overall savings or modelpromotion. Evidence: proof-update/HERMES-SETUP-TEST.md and Ringer204033Z-p560510-ddca048a.

## gemini-4-argon-medium (gemini subscription worker)
- 2026-10-18 bug-fix (`omabrain-bar-theme-fix`, 6 QML files + `tests/check_qml.py` for Qt 6.12 `Commons.Color` qualification): substance passed on attempt 1, recorded attempt 2 (156.6k tokens, 330.1s total) because the coordinator's patch-export check ran `git add -A && git diff --cached` with `text=True` and hit `UnicodeDecodeError` on binary files created inside `{taskdir}/.runtime/` by the subscription worker sandbox. Lesson for check authors: when exporting patches from a subscription worker worktree, pass explicit pathspecs (`git add -- <owned-paths>`) or exclude `.runtime/` so sandbox runtime state is never staged.


## 2026-10-20 app-audit remediation execution record

- One job, `omabrain-backsift-audit-fixes`: Codex gpt-6.1-sol high produced three isolated implementation lanes. Scoped product checks passed after generated evidence was separated from source ownership and one cache-aware fixture was aligned. Passing native tests still missed a request/publication ordering interleaving; the coordinator confirmed it with an independent Qt harness.
- Codex reached its five-hour subscription cap. Automatic fallback used OpenRouter GLM-5.3 for two broad reviews (both1200s worker timeouts, no final reports) and a coupled integration task (1500s timeout, useful baselines/partial code). GLM-5.3 Flash supplied remaining code but timed out1200s while diagnosing two fixture expectations. A narrowly prescribed two-fixture repair on GLM-5.3 Flash passed its full executed gate in204.9s:116 suite cases,32 Qt and4 QML checks. These are versions of one job, not independent promotion evidence or a global model recommendation.
- Coordinator preserved all failed states/logs; excluded incomplete reviewer fixture failures; verified source hashes, installed native/CLI/GUI, real export and live cache. No harness/routing policy changed. Local note appended alongside existing work; no commit or push.

## 2026-10-27 corporate presentation formatter

- Codex gpt-6.1-sol high passed two structural implementation/repair gates, but coordinator rendering caught invented textbox borders, undersized content, low-contrast icons and a false footer. A bounded Sol medium correction passed cumulative content, geometry, contrast and DrawingML-order checks. For template-conversion jobs, require real rendered acceptance alongside XML preservation; worker passes alone did not establish the requested visual match. Three tasks are rounds of one job, not promotion evidence. Final source and receipts: `~/Work/GitHub/sw-presentation-formatter/v2-run/final-corrections` and `v2-verification.json`; no commits or pushes.

## 2026-11-08 repository integration evidence

- Codex gpt-6.1-sol medium/high resolved isolated dependency and upstream-merge tasks. Linked worktree source access did not include the external Git index, so the coordinator staged the reviewed resolutions. One independent checker lacked the worker's temporary CMake PATH; repeating that checker with the same tool passed. A full historical diff included 200 MB of upstream binary assets and exceeded the 20 MB export limit; a diff against current upstream kept the custom changes reviewable. A restored file passed runtime tests while its deletion remained staged: final index read-back was necessary before committing. These observations are one job, not model-promotion evidence or a routing-policy change.

- An intermittent Omarchy CI investigation used Sol medium then high scouts. They proved a forced FileView watcher window but did not reproduce the original acknowledged sequence; delivery PASS was not a repair verdict. Prefer matching-run trace collection before further local probes. Sol medium added diagnostics; an independent induced failure caught absent native console records despite all 18 normal cases passing. Sol low corrected the documented CLI logging flags, and the checker then verified both the 18 cases and captured native records on failure. All are rounds of the same job, with no promotion claim.

## Local notes preserved from the previous checkout
## MiMo V2.5 through OpenCode
- 2026-10-17 (wayshare-17, code-fix diagnostic): one admitted OpenRouter attempt passed Ringer's check in 543.8 seconds. Four encrypted-session tests passed; the coordinator independently verified 179 portable tests passed and one ignored. Production source was unchanged and the reported native failure was not reproduced. The sandbox's long TMPDIR broke an existing Unix-socket test; a short writable temporary path resolved that test-environment failure. Keep the one-attempt limit and review coverage before treating a passing diagnostic as a fix.

- 2026-10-16: code-feature x3 (`omasift-build`, opus medium) + review (`omasift-interrogate-review`, sonnet medium): all 3 opus build lanes (`engine-core` 6-module Python FTS5/MCP engine + 31 tests, `native-app` C++17/Qt6 Quick app + 5 offscreen workspace screenshots, `bar-plugin` Quickshell widget + 23 security/QML tests) passed attempt 1 against a shared `CONTRACT.md` and bootstrap `bin/omasift-core` stub. Sonnet medium `interrogate` review passed attempt 1 (168s) and caught 3 concrete edge cases (`Text.PlainText` missing in `Main.qml`, year-less UK date rollover, and pre-export backup staging in `export.py`).
Evidence: ~/Work/GitHub/hermes-operational-audit-2026-10-16/benefit-update/FINAL-OUTCOME.md; VPS /srv/agents/runs/software-work/{replay-20261016,primary-20261016}/.

## gemini-4-carbon-medium (gemini subscription worker)
- 2026-11-28 code-feature (`gemini4-standardisation-and-agy-nudge`, 6 files updating `ringer_nudge_antigravity.py`, `gemini_worker.py`, `gemini_api_worker.py` and unit tests): substance passed cleanly on attempt 1 (82/82 targeted tests green, 173.1k tokens, 459.5s), while the task check failed because `ringer_check_sandbox.py` mounts paths outside `{taskdir}` read-only unless `preflight_write_paths` declares the external patch-export directory, and `unittest discover` hit three pre-existing Omarchy `/usr/bin/opencode` host assumptions in `WrapperPreflightTests`. Declare `preflight_write_paths` when exporting patches out of worktrees and scope checks to targeted test modules.
- 2026-12-02 code-feature x2 + doc-update x2 (`ringer-four-subscription-workers` and `ai-brain-four-harness-parity`): all 4 tasks passed attempt 1 on native Antigravity subscription; running `--baseline` first caught a one-liner `SyntaxError` and an ungranted external validator path in `run_isolated_check` before spawning any worker tokens.

## gemini-4-hydrogen-high (gemini subscription worker)
- 2026-12-05 content x10 (`lantern-and-bell-chapters`, one Daggerheart chapter JSON each, 6,400 to 9,900 words): Ringer recorded all 10 as FAIL because the check sandbox could not see the validator at an absolute repo path outside `{taskdir}` (MODULE_NOT_FOUND). The coordinator reran the same validator on the host and all 10 passed (schema, SRD names, Battle Points, flags, size); prose quality good on review. Lesson for check authors: copy the validator and its data into the task dir (or grant the path) and run `--baseline` against a sample file, which would have shown the collision before any worker spent tokens.

## gemini-4-neon (gemini subscription worker)
- 2026-12-07 code-feature x2 (`local-ai-option3-option1`, macOS Apple Silicon host, `gemini-4-neon` medium): both parallel workers produced complete, spec-faithful deliverables (`qwen-local` / `inkling-local` memory-wall telemetry + 6 config updates, and 1,834-line stdlib `local-ai-bench` + 20 unit tests) in file-edit-only mode (`--mode accept-edits` auto-denies headless `run_command`). Round 1 failed before editing because `workdir` was placed under the parent conversation's `~/.gemini/antigravity-cli/brain/` directory (triggering `agy`'s artifact-directory guard); moving `workdir` to `~/.ringer/work/<job>` resolved it immediately. In Round 2, `option3` passed coordinator local verification immediately (only its worker-authored relative `../inputs` path and `os.kill` failed inside Seatbelt check-copy), and `option1` passed 19/20 unit tests on attempt 1 (1 mock-router branch fix in `test_bench.py` made all checks green). Also fixed macOS `go-keyring-base64:` Keychain token decoding in `ringer_billing.py` so native `gemini` admission probes succeed on macOS (28/28 unit tests passed).

## 2026-12-08: survey-line-v2 (static site restyles, gemini-4-neon-high)

- Ringer checks run in a sandbox with no network that sees only `check_read_paths`. A check that calls a harness outside the worktree, starts an HTTP server or drives Chrome fails with exit 127 or a socket error, whatever the worker did. Round 1 failed 4/4 this way while the host re-run passed 4/4.
- Pattern that works: the worker runs the full check itself (render included) and stamps the sources it rendered with a hash; the Ringer check runs a static mode that re-runs the offline gates and verifies the stamp against the current files. Round 2: 4/4 first-attempt PASS.
- Neon high handled four disjoint site restyles from one long brief well. The failure was upstream of the model: the portfolio repo was behind the live release, so the worker restyled stale copy. Diff live against the repo before dispatch, and add a gate that checks every sentence of copy survives.
- Round 3 (lab, Open Brain): git does not work inside the check sandbox (the worktree's .git file points outside it), so a gate like `[ -z "$(git status --porcelain -- path)" ]` passes without checking anything. Compare against a clean checkout listed in `check_read_paths` instead, and give every gate a deliberate-change test. node_modules is read-only there too, so a Vite/Astro rebuild fails; verify the hash-stamped build from the worker's full run.
- Neon high met an over-strict checker rule (no hex in inline styles) by stripping Shiki syntax colours with a regex in the layout. Checks reward the letter of a rule: when a worker writes a workaround, fix the rule and add a gate that fails on the workaround.
