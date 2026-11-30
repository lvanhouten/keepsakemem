# KeepsakeMem: HYPOTHESES.md (Paper 1)

Status: draft, revised 2026-11-30 after an independent review. Commit once the pre-commit checks under Open questions are done, and before a systematic literature review or any experiment run. After committing, change nothing silently: every change gets a dated entry in the change log.

## Research question

For one frozen configuration (the chat model, embedding model and memory granularity below), on long-term conversational memory benchmarks: does retrieval weighted by time-decaying memory strength, with stability reinforced only when a memory is actually used, outperform plain similarity retrieval? And does reinforcement add anything beyond recency?

## Frozen setup

- **Chat model:** Qwen3.5-9B, 8-bit quantisation, thinking mode off. Record the exact checkpoint revision, and the quantisation format and tool, before committing.
- **Embedding model:** Qwen3-Embedding-0.6B, with one fixed query instruction used by every condition ("Given a question about a past conversation, retrieve the conversation turns that help answer it."); memories are stored without an instruction. The instruction is written for questions, but replay cues are ordinary turns, so it also shapes what replay retrieves. It is the same for every condition.
- **Embeddings:** every memory and every cue is known in advance, so all embeddings are computed once before any run, and the embedder is unloaded while the chat model runs.
- **Judge model:** Claude Sonnet 5.5 (`claude-sonnet-5-5`) through the Anthropic Message Batches API, with thinking off (`thinking: {type: "between_tools"}`), effort `low`, and the verdict returned as structured output. Record the API version, SDK version and the `model` field of every response.
- **Runtime:** vLLM under WSL2 for benchmark runs (Ollama for development only).
- **Hardware:** RTX 5070 Ti, 16 GB.
- **Benchmarks:** LoCoMo `locomo10.json` (primary, 10 public conversations, 5,882 turns); LongMemEval `longmemeval_s_cleaned.json` (H3 only). Both downloaded 2026-11-30:
  - `locomo10.json`: github.com/snap-research/locomo at commit `3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376`, SHA-256 `79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4`.
  - `longmemeval_s_cleaned.json`: huggingface.co/datasets/xiaowu0162/longmemeval-cleaned at revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`.
- **Clock:** the benchmarks' own session timestamps, so decay runs on simulated time. Every turn takes its session's timestamp.
- **Memory store:** SQLite with brute-force cosine similarity. One memory per conversation turn.
- **Retrieval budget:** 1,500 tokens of retrieved memories for every condition, with sensitivity checks at 500 and 3,000 tokens. Tokens are counted with the chat model's tokenizer over each memory's full rendered string, including its label and date.
- **Prompts:** identical across conditions, stored in the repo, developed only on development data (see Answer key isolation), and frozen with their commit hash recorded here before any condition answers a LoCoMo question.

## Memory model

Each memory has a stability S (in days) and a time t since it was stored or last reinforced. Its strength R is the probability-like value the forgetting curve assigns at t. Both curves are anchored so that R = 0.9 when t = S, so S means the same thing under either curve and only the shape differs.

- **Exponential curve:** R = 0.9^(t / S).
- **Power-law curve:** R = (1 + F · t / S)^(-d), with d = 0.5 and F = 0.9^(-1/d) - 1 = 19/81, the values FSRS-4.5 uses.
- **Starting stability:** every memory starts at S0. S0 is a tuned parameter (see Runs and tuning).
- **Reinforcement:** S ← S · (1 + a · (1 - R)), with R measured just before reinforcement, then t resets to 0. The fixed gain a = 4 applies to every reinforcing condition. Because the gain scales with how much the memory had faded, reinforcing a memory that was just reinforced does almost nothing, which builds in the spacing effect. Three consequences follow. One event multiplies S by at most 5. Growth across events is uncapped, so a memory reinforced in several well-spaced sessions effectively stops decaying. Because turns share their session's timestamp, only the first reinforcement of a memory within a session has any effect.
- **Retrieval score:** score = (1 - w) · cosine similarity + w · R, where w is the strength-versus-relevance weight. w is a tuned parameter.
- **Memory text:** `[<session date>] <speaker>: <text>`, followed by `[image: <caption>]` when the turn shares an image. The same string is embedded and shown to the model.
- **Filling the budget:** memories are taken in descending score order. A memory that would exceed the remaining budget is skipped and the fill continues down the ranking. Ties break by memory ID.
- **Prompt order:** the chosen memories are shown in chronological order and labelled M1, M2 and so on in that order.

## Conditions

1. **Flat:** top matches by cosine similarity only (main baseline). No tuned parameters.
2. **Recency:** the exponential curve with reinforcement switched off, so R depends only on time since the memory was stored. S0 plays the role of the recency time constant.
3. **Exponential decay, retrieval-gated:** stability reinforced whenever a memory is retrieved. Its reinforcement does not depend on model output, so it drafts no turns during replay.
   - **3b. Exponential decay, random-gated:** at each replay step, reinforces a uniformly random subset of the retrieved memories, of the same size as the number condition 4 cited at that step for the same conversation, grid point and run (or all of them, if fewer were retrieved). The draw uses a recorded seed. It matches how many memories condition 4 reinforces, leaving only which ones as the difference. It drafts no turns.
4. **Exponential decay, use-gated:** stability reinforced only when the model's draft cites the memory.
5. **Power-law decay, use-gated:** as condition 4, with the power-law curve.
6. **Full-context reference:** the whole conversation in the prompt. LoCoMo only. It is a reference point, not an upper bound: a 9B model can do worse with a long prompt than with good retrieval.

All decay conditions give every memory the same starting stability. Emotional weighting is out of scope for paper 1.

## Hypotheses

There are five confirmatory tests: P1 and P2 address the research question, and H1, H2 and H4 address the mechanism. H3 is pre-specified but exploratory, because its subset rule fired on the pre-commit counts (see H3). Each confirmatory test is defined under Planned analysis and has one of three outcomes: supported, falsified or inconclusive. The smallest effect of interest is d = 2 percentage points of accuracy.

### P1: Use-gated decay beats flat retrieval

- **Prediction:** condition 4 has higher answer accuracy than condition 1 on LoCoMo.
- **Rationale:** this is the research question. Strength weighting should help when the answer was discussed recently or used repeatedly. LoCoMo asks many questions about old details, which works against it, so a loss is a plausible outcome and will be reported as such.
- **Test:** accuracy difference (condition 4 minus condition 1) on all confirmatory LoCoMo questions.
- **Supported if:** the interval lies entirely above zero.
- **Falsified if:** the interval lies entirely below +d.
- Otherwise inconclusive.

### P2: Reinforcement adds to recency

- **Prediction:** condition 4 has higher answer accuracy than condition 2 on LoCoMo.
- **Rationale:** if strength weighting helps only because newer is better, recency alone captures the gain.
- **Test, supported, falsified:** as P1, with condition 2 in place of condition 1.

### H1: Use-gated beats dose-matched random reinforcement

- **Prediction:** condition 4 has higher answer accuracy than condition 3b on LoCoMo.
- **Rationale:** choosing which memories to reinforce by use should beat reinforcing the same number at random. If it doesn't, any gain comes from how much is reinforced, not which.
- **Test, supported, falsified:** as P1, with condition 3b in place of condition 1.
- Condition 4 versus condition 3 (reinforcement as usually deployed, where reinforcing everything retrieved may create a rich-get-richer loop) is reported as exploratory.

### H2: Power-law beats exponential decay on old details

- **Prediction:** condition 5 beats condition 4 on questions whose evidence comes from early sessions.
- **Rationale:** a power-law curve has a longer tail, so old memories stay retrievable longer. The curve also changes reinforcement, since the gain depends on 1 - R.
- **Early-session question:** a confirmatory LoCoMo question whose evidence turns all fall in the first third of that conversation's sessions (sessions 1 to ceil(n / 3) of n). Questions with evidence both inside and outside the first third, and questions with missing or unresolvable evidence, are excluded from this subset. Pre-commit count: 468 questions (170 excluded as mixed, 7 for missing or unresolvable evidence).
- **Test:** accuracy difference (condition 5 minus condition 4) on the early-session subset.
- **Supported if:** the interval lies entirely above zero.
- **Falsified if:** the interval lies entirely below +d.
- Otherwise inconclusive.

### H3: Decay helps when facts change and hurts when they don't (exploratory)

- **Status:** exploratory. The pre-commit counts gave 72 update questions, 49 stable-fact questions and 71 control questions, so the stable subset falls below 50 and the rule below applies. The counts also showed a second problem: the stable-fact histories span only 9 to 11 days, with evidence 5 to 11 days before the question, while the update histories span 25 to 304 days (median 80). The contrast therefore mixes fact stability with evidence age measured in days, the unit S0 is tuned in. H3 is still analysed exactly as defined here and reported as exploratory.
- **Prediction:** condition 4 beats condition 1 on knowledge-update questions, but loses to it on questions about stable old facts.
- **Rationale:** strength weighting favours recent and frequently used information, which helps when facts are updated and hurts when an old fact is still true.
- **Update questions:** LongMemEval_S's knowledge-update questions, excluding abstention questions.
- **Stable old facts:** LongMemEval_S's single-session-user and single-session-assistant questions, excluding abstention questions, whose evidence sessions all fall in the first half of that question's history, ranked by session date (ties keep file order). Single-session-preference questions are excluded because their reference answers describe preferences rather than facts. Both subsets come from one benchmark so that benchmark differences can't explain the contrast.
- **Selection caveat:** the stable subset is selected for old evidence and the update subset is not, so part of the stable-side prediction follows from selection. A control subset of the same single-session types with all evidence in the second half is reported alongside, as exploratory.
- **Subset sizes:** 72 update, 49 stable-fact and 71 control questions. If either subset has fewer than 50 questions, H3 becomes exploratory and the confirmatory family shrinks to five tests.
- **Test:** two accuracy differences (condition 4 minus condition 1), one per subset.
- **Supported if:** the update interval lies entirely above zero and the stable-fact interval lies entirely below zero.
- **Falsified if:** either interval lies entirely on the side opposite its prediction, or both intervals lie entirely inside (-d, +d).
- Otherwise inconclusive. Conditions 3, 3b and 5 on these subsets are also reported.

### H4: Self-citation over-claims memory use

- **Prediction:** the model cites memories that are not needed for its answer.
- **Rationale:** models tend to cite plausible-looking context they didn't actually rely on.
- **Scope:** H4 concerns citations made while answering benchmark questions. The replay-time citations that drive reinforcement come from a different task (drafting a chat turn) and are covered by exploratory checks.
- **Needed citation:** removing that memory alone turns a correct answer incorrect.
- **Test:** pooled citation precision over the H4 sample: needed citations divided by cited memories.
- **Supported if:** the interval's upper bound is below 0.9.
- **Falsified if:** the interval's lower bound is 0.9 or more, meaning citations match ablation closely.
- Otherwise inconclusive. The point estimate is always reported.

## Planned analysis

### Metrics

- **Answer accuracy, primary:** the LLM judge, with a frozen prompt stored in the repo. The judge sees only the question, the reference answer and the model's answer, never the condition. The judge's sampling can't be fixed at temperature 0, so each distinct (question, answer) pair is judged once, the verdict is cached and reused, and all verdicts are published with the code so the results stay checkable after the judge model is retired. Failed, expired or refused judge requests are resubmitted once; any that still fail are reported and excluded pairwise from all conditions.
- **Judge validation:** 150 answers sampled with a recorded seed, stratified by condition and LoCoMo category, hand-graded blind to condition and to the judge's verdict before any confirmatory analysis. Report raw agreement and Cohen's kappa. If kappa is below 0.8, the judge prompt may be revised once using development data only, the validation is repeated on a fresh sample, and the revision is logged in the change log.
- **Answer accuracy, secondary:** token F1 against the reference answers, computed with LoCoMo's own evaluation script (commit recorded), for comparison with earlier papers. LongMemEval results are not comparable with published LongMemEval numbers, which use the benchmark's own GPT-4o judge prompts.
- **Retrieval accuracy:** recall of LoCoMo's evidence turns among retrieved memories, over questions with resolvable evidence.

### Questions

- **Confirmatory LoCoMo questions:** all except the adversarial (unanswerable) category: 1,540 of 1,986. The release's numeric categories map as 1 multi-hop (282 questions), 2 temporal (321), 3 open-domain (96), 4 single-hop (841) and 5 adversarial (446). The mapping was checked against the data: 98% of category 1 questions cite more than one evidence turn against 5% of category 4, category 2 questions ask "when", and category 5 questions carry `adversarial_answer` instead of `answer`. Adversarial questions are reported separately as exploratory.
- **Missing evidence:** LoCoMo questions with missing or unresolvable evidence IDs (7 confirmatory questions) are excluded from the H2 subset and from retrieval recall. They remain in P1, P2 and H1.
- **Reference answers:** no reference answer is corrected. Items found to be wrong during hand grading are listed, and a sensitivity analysis without them is reported as exploratory.
- **LongMemEval:** abstention questions (IDs ending in `_abs`) are excluded everywhere.

### Runs and tuning

- **Run:** the full pipeline from an empty store: replay, tuning on each fold's training conversations, and held-out answering. Each condition has 3 runs, each with its own tuning result. The chat model runs at temperature 0.
- **Tuning:** 5-fold cross-validation over the 10 LoCoMo conversations (tune on 8, test on 2, rotating), with fold assignment fixed by a recorded random seed. Conditions 2, 3, 3b, 4 and 5 share one grid: S0 in {1, 7, 30, 90, 365} days and w in {0.02, 0.05, 0.1, 0.25, 0.5}. In each fold and run, each condition picks the grid point with the highest pooled primary-metric accuracy over the training conversations' confirmatory questions. Ties go to the smaller w, then the larger S0. Condition 3b at each grid point is yoked to condition 4 at the same grid point.
- **Grid edges:** if more than half of a condition's 15 selections (5 folds × 3 runs) sit on an edge of either parameter, its results are flagged as edge-limited.
- **Replay reuse:** a replay's result depends only on the conversation, condition, grid point and run, not on the fold, so each replay runs once and is shared across folds.
- **Pooling:** within a run, every LoCoMo question is answered exactly once on held-out parameters. A question's score is its mean over the 3 runs.
- **Parameters for LongMemEval:** each condition uses the grid point with the highest pooled accuracy over all 10 LoCoMo conversations, averaged over the 3 runs, with ties broken as above. LongMemEval is never used for tuning.
- **Sensitivity budgets:** the 500 and 3,000 token runs repeat replay and answering for every condition, reusing each fold's and run's grid choice from the 1,500 token runs.

### Confidence intervals

- **LoCoMo:** two-stage paired bootstrap: resample the 10 conversations with replacement, then resample questions within each drawn conversation. Percentile intervals, 10,000 resamples, recorded seed. Ten clusters make these intervals wide and only approximately calibrated; that is the honest size of the evidence from 10 conversations. A question-level bootstrap is reported alongside as a sensitivity analysis, labelled as conditional on these 10 conversations. For each LoCoMo test, the per-conversation differences and the number of conversations with a positive difference are also reported.
- **LongMemEval:** each question has its own history, so questions are independent units, and the paired bootstrap resamples questions.
- **Level:** confirmatory intervals are 99% intervals (Bonferroni across five tests). H3's two intervals use the same level for comparability; requiring both to hold needs no further correction.
- **Minimum detectable effect:** reported for each confirmatory test, computed from the bootstrap distribution.
- **Small subsets:** if the H2 subset has fewer than 50 questions, its result is reported as underpowered and treated as inconclusive.

### Manipulation checks

Reported per condition, conversation and run:

- the number of reinforcement events with non-zero gain;
- the share of memories with S > S0 at the snapshot;
- the distribution of R at the snapshot;
- the overlap of each condition's retrieved sets for the benchmark questions with Flat's and Recency's;
- the between-run variation of the snapshot (share of memories whose S differs across runs).

**Interpretability rule:** if fewer than 5% of condition 4's memories have S > S0 at the snapshot, or its retrieved sets for the benchmark questions match Recency's on more than 95% of slots (both pooled over conversations and runs), then P2, H1 and H2 are reported as not diagnostic of reinforcement, whatever their intervals.

### H4 procedure

- **Sample:** 200 answers drawn with a recorded seed from condition 4's pooled held-out answers in run 1, among confirmatory questions answered correctly with at least one citation.
- **Stability rerun:** before ablating, rerun each sampled answer once unchanged. If the verdict changes with nothing removed, the answer is unstable and is dropped from the sample; the number dropped is reported.
- **Ablation:** for each cited memory, rerun the question with only that memory removed from the prompt, keeping the other memories and their labels unchanged and not backfilling the budget, then judge the new answer.
- **Placebo:** for each sampled answer, also remove one uncited retrieved memory chosen at random (recorded seed). Its flip rate is reported as the base rate against which cited-memory flips are read.
- **Interval:** precision's interval is bootstrapped over answers.

### Exploratory results

Everything outside the confirmatory tests is labelled exploratory and reported without multiple-comparison correction: per-category breakdowns; the 500 and 3,000 token budgets; condition 4 versus condition 3; H3, with conditions 3, 3b and 5 on its subsets and its late-evidence control subset; token F1; retrieval accuracy; adversarial questions; the analysis without known-bad reference answers; the manipulation checks; H4's placebo flip rate; H4's all-cited ablation (rerun each sampled answer with all its cited memories removed, and report how often that changes the verdict when no single removal did); replay-time citations (the share citing a memory from an earlier session); and for H2, the condition 5 minus condition 4 difference plotted against evidence age in days.

### Answer key isolation and development data

- **Two views:** the loader returns a dialogue view (speaker, text, session timestamp, image caption, an opaque sequential ID) and a grading view (reference answers, categories, evidence). Only the evaluation harness receives the grading view.
- **LongMemEval:** `has_answer` is stripped from every turn (it marks 896 evidence turns), and session IDs are replaced by sequential integers before anything is stored. This matters because evidence session IDs carry an `answer_` prefix.
- **LoCoMo:** only each turn's `speaker`, `text` and `blip_caption` are loaded. The `img_url`, `query` and `re-download` turn fields, and the `observation`, `session_summary` and `event_summary` conversation fields, are never loaded.
- **Test:** an automated test permutes every reference answer and evidence field and asserts that all prompts, retrievals and reinforcement logs are byte-identical.
- **Use of evidence:** evidence is used only for grading, for defining the H2 and H3 subsets, and for the pre-commit subset counts.
- **Development data:** prompts, the judge prompt and all plumbing are developed only on LongMemEval_S questions outside the H3 subsets and the control subset, or on synthetic conversations.

### Compute and descoping

- **Compute table:** estimated from the pre-commit counts. Calls per second and peak VRAM: [fill in from the smoke test before committing].

  | Stage | Chat-model calls |
  |---|---|
  | LoCoMo replay drafts, conditions 4 and 5, 25 grid points, 3 runs | 882,000 |
  | LoCoMo replay drafts at the 500 and 3,000 token budgets | 71,000 |
  | LoCoMo answers for tuning and held-out evaluation, all conditions, 3 runs | 587,000 |
  | LoCoMo answers at the 500 and 3,000 token budgets | 55,000 |
  | LongMemEval replay drafts, conditions 4 and 5, 3 runs (95,357 turns per pass) | 572,000 |
  | Total | about 2.2 million |

  Judge requests number up to about 650,000 before deduplication, about $450 at batch pricing.
- **Descoping order:** if the measured budget is exceeded, first drop LongMemEval, since it serves only the exploratory H3: condition 5 on it first (about half its replay cost), then the rest of it. Then drop the 3,000 token budget, then the 500 token budget. The number of runs and the grid are never reduced.

### Reporting

Report every planned result, including those that contradict these hypotheses.

## Memory protocol

- **Retrieval by code, not the model:** for each cue, every memory is scored as defined under Memory model, and the top memories that fit the token budget go into the prompt. The model never searches memory itself.
- **Turn-by-turn replay:** each conversation is replayed in order on the benchmark clock. Before each turn after the first, the system retrieves memories using the immediately preceding turn as the cue. In conditions 4 and 5, the model sees the retrieved memories and the preceding turn only, drafts the turn as its actual speaker, and returns JSON with the draft first and then the labels of the memories it used (an empty list is allowed); the labels are restricted to those shown, using vLLM structured output. The draft is discarded and the real turn is then stored as a new memory, so a turn can never retrieve itself. Cited memories are reinforced in conditions 4 and 5, all retrieved memories in condition 3, and a matched random subset in condition 3b.
- **Answering:** the model returns JSON with the answer first and then the labels of the memories it used, with the same restriction.
- **Frozen evaluation:** benchmark questions are answered against a frozen snapshot of memory taken after replay, using the question as the cue, with no reinforcement, so question order can't affect results. Strength is computed at the timestamp of the conversation's last session for LoCoMo, and at each question's `question_date` for LongMemEval.
- **LongMemEval replay:** only the histories of questions in the two H3 subsets and the control subset are replayed. 211 of the 500 histories are not stored in date order, so sessions are replayed sorted by date, with ties keeping file order. 41 non-abstention questions have an evidence session dated after the question, so t is clamped at zero.
- **History spans:** S0 is tuned in days on LoCoMo, whose conversations span 166 to 293 days (median 238). LongMemEval's update histories span 25 to 304 days (median 80), and its single-session histories 1 to 11 days.

## Open questions

Pre-commit checks, to finish before committing:

1. Run a throughput and memory smoke test on synthetic prompts: the exact quantised checkpoint, 2K-token prompts with constrained JSON output, and one 30K-token prompt. Record the quantisation format, calls per second and peak VRAM, and fill in the compute table.
2. If the measured throughput doesn't fit the plan, descope before committing, not after.

The data counts were done on 2026-11-30 and are filled in above. They read only question types, evidence positions and timestamps, never model output.

## Change log

- 2026-11-29: initial draft.
- 2026-11-29: settled the open questions before committing: 5-fold cross-validation; temperature 0 with 3 runs and a paired bootstrap; LLM judge as primary metric with token F1 secondary; 1,500-token retrieval budget with 500 and 3,000 sensitivity checks and a fixed query instruction; a 200-answer ablation sample for H4. Added the memory protocol: retrieval by code, turn-by-turn replay, and a frozen snapshot for evaluation.
- 2026-11-30: before committing, defined a confirmatory test with support and falsification criteria for each hypothesis; defined the early-session subset (H2), the update and stable-fact subsets (H3), and citation need and precision (H4). Added the Memory model section: curves anchored at R = 0.9, a spacing-aware reinforcement rule, the retrieval score and the budget fill rule. Recast the recency condition as decay without reinforcement. Fixed the tuning grid, how LongMemEval borrows LoCoMo-tuned parameters, Bonferroni-corrected 98.75% intervals, the exclusion of adversarial questions, a minimum subset size, and the replay perspective and cue. Restricted H3 to LongMemEval_S and condition 4 versus condition 1. Named the judge model and settings, and added verdict caching and publication.
- 2026-11-30: revised after an independent review, still before committing. Added P1 (condition 4 versus Flat) and P2 (condition 4 versus Recency) as confirmatory tests of the research question. Added condition 3b, a dose-matched random-gated control, and retargeted H1 to condition 4 versus 3b. Replaced the two-way decision rules with supported, falsified and inconclusive outcomes using a smallest effect of interest of 2 points, and dropped H4's lower bound. Switched LoCoMo intervals to a two-stage conversation-then-question bootstrap at 99.17% (six tests), and defined a run as the full pipeline including tuning. Widened the grid to five values of S0 and w with an edge flag, and simplified the LongMemEval parameter rule. Widened H3's stable subset to two single-session types with a late-evidence control and a fallback to exploratory below 50 questions. Added manipulation checks with an interpretability rule, an H4 placebo ablation and pooled precision, judge validation with a kappa threshold, answer-key isolation for LongMemEval's `has_answer` and LoCoMo's summary fields, development-data rules, the memory text format, chronological prompt order, skip-and-continue budget filling, the LongMemEval clock and replay scope, renamed condition 6 a reference, and added pre-commit checks for data counts and throughput.
- 2026-11-30: filled in the pre-commit data counts, still before committing. Recorded both data files' sources and hashes, the LoCoMo category mapping and counts, the H2 subset size and the missing-evidence count. The H3 stable subset has 49 questions, so H3 became exploratory under its own rule, leaving five confirmatory tests at 99% intervals; the counts also showed that H3's subsets differ in evidence age. Ranked LongMemEval halves by session date after finding 211 histories out of date order, replayed sessions in date order, clamped t at zero for evidence dated after the question, listed the LoCoMo turn fields that are never loaded, and added the compute estimate. Moved LongMemEval to the front of the descoping order, since it now serves only an exploratory result.
