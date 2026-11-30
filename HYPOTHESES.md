# KeepsakeMem: HYPOTHESES.md (Paper 1)

Status: draft, revised 2026-11-30 after two independent reviews. Commit as final once the pre-commit checks under Open questions are done, and before a systematic literature review or any experiment run. After that, change nothing silently: every change gets a dated entry in the change log.

## Research question

For one frozen configuration (the chat model, embedding model and memory granularity below), on long-term conversational memory benchmarks: does retrieval weighted by time-decaying memory strength, with stability reinforced only when a memory is actually used, outperform plain similarity retrieval? And does reinforcement add anything beyond recency?

## Frozen setup

- **Chat model:** Qwen3.5-9B, 8-bit quantisation, thinking mode off. Record the exact checkpoint revision, and the quantisation format and tool, before committing.
- **Embedding model:** Qwen3-Embedding-0.6B, with one fixed query instruction used by every condition ("Given a question about a past conversation, retrieve the conversation turns that help answer it."); memories are stored without an instruction. The instruction is written for questions, but replay cues are ordinary turns, so it also shapes what replay retrieves. It is the same for every condition.
- **Embeddings:** every memory and every cue is known in advance, so all embeddings are computed once before any run, and the embedder is unloaded while the chat model runs. A cue is embedded as `<speaker>: <text>` with the query instruction; a question is embedded as its text with the query instruction.
- **Judge model:** Claude Sonnet 5.5 (`claude-sonnet-5-5`) through the Anthropic Message Batches API, with thinking off (`thinking: {type: "between_tools"}`), effort `low`, and the verdict returned as structured output. Record the API version, SDK version and the `model` field of every response.
- **Runtime:** vLLM under WSL2 for benchmark runs (Ollama for development only).
- **Hardware:** RTX 5070 Ti, 16 GB.
- **Benchmarks:** LoCoMo `locomo10.json` (primary, 10 public conversations, 5,882 turns); LongMemEval `longmemeval_s_cleaned.json` (H3 only). Both downloaded 2026-11-30:
  - `locomo10.json`: github.com/snap-research/locomo at commit `3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376`, SHA-256 `79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4`.
  - `longmemeval_s_cleaned.json`: huggingface.co/datasets/xiaowu0162/longmemeval-cleaned at revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`.
- **Counts:** every count in this document comes from `scripts/precommit_counts.py`, which states its parsing rules and reads only question types, evidence positions, timestamps and turn lengths.
- **Clock:** the benchmarks' own session timestamps, so decay runs on simulated time. Every turn takes its session's timestamp, and t is measured in fractional days.
- **Sessions:** a LoCoMo session is a `session_N` key holding at least one turn. Date keys without a matching session (conversation 1 has date keys for 35 sessions but turns for 19) are ignored.
- **Memory store:** SQLite with brute-force cosine similarity. One memory per conversation turn.
- **Retrieval budget:** 1,500 tokens of retrieved memories for every condition, with sensitivity checks at 500 and 3,000 tokens. Tokens are counted with the chat model's tokenizer over each memory's full rendered string, including its label and date.
- **Prompts:** identical across conditions, stored in the repo, developed only on development data (see Answer key isolation), and frozen with their commit hash recorded here before any condition answers a LoCoMo question.

## Memory model

Each memory has a stability S (in days) and a time t since it was stored or last reinforced. Its strength R is the probability-like value the forgetting curve assigns at t. Both curves are anchored so that R = 0.9 when t = S, so S means the same thing under either curve and only the shape differs.

- **Exponential curve:** R = 0.9^(t / S).
- **Power-law curve:** R = (1 + F · t / S)^(-k), with k = 0.5 and F = 0.9^(-1/k) - 1 = 19/81, the values FSRS-4.5 uses. The curves cross at t = S: the power-law curve is slightly lower before it and higher after it.
- **Starting stability:** every memory starts at S0. S0 is a tuned parameter (see Runs and tuning).
- **Reinforcement:** S ← S · (1 + a · (1 - R)), with R measured just before reinforcement, then t resets to 0. The fixed gain a = 4 applies to every reinforcing condition, so every result about reinforcement is conditional on a = 4. Because the gain scales with how much the memory had faded, reinforcing a memory that was just reinforced does almost nothing, which builds in the spacing effect. Three consequences follow. One event multiplies S by at most 5. Growth across events is uncapped, so a memory reinforced in several well-spaced sessions effectively stops decaying. Because turns share their session's timestamp, only the first reinforcement of a memory within a session has any effect.
- **Retrieval score:** score = (1 - w) · cosine similarity + w · R, where w is the strength-versus-relevance weight. w is a tuned parameter.
- **Memory text:** `[<session date>] <speaker>: <text>`, followed by `[image: <caption>]` when the turn shares an image. The same string is embedded and shown to the model.
- **Filling the budget:** memories are taken in descending score order. A memory that would exceed the remaining budget is skipped and the fill continues down the ranking. Ties break by memory ID.
- **Prompt order:** the chosen memories are shown in chronological order and labelled M1, M2 and so on in that order.

## Conditions

1. **Flat:** top matches by cosine similarity only (main baseline). No tuned parameters.
2. **Recency:** the exponential curve with reinforcement switched off, so R depends only on time since the memory was stored. S0 plays the role of the recency time constant.
3. **Exponential decay, retrieval-gated:** stability reinforced whenever a memory is retrieved during replay. Its reinforcement does not depend on model output, so it drafts no turns.
   - **3b. Exponential decay, random-gated:** at each replay step, reinforces a uniformly random subset of its own retrieved memories that have not yet been reinforced in the current session. The subset's size equals the number of condition 4's citations at that step, for the same conversation and grid point, that had non-zero gain (or all eligible memories, if fewer). The draw uses a recorded seed. It matches how many effective reinforcements condition 4 makes, leaving only which memories as the difference. It drafts no turns.
4. **Exponential decay, use-gated:** stability reinforced only when the model's draft cites the memory.
5. **Power-law decay, use-gated:** as condition 4, with the power-law curve.
6. **Full-context reference:** the whole conversation in the prompt. LoCoMo only. It is a reference point, not an upper bound: a 9B model can do worse with a long prompt than with good retrieval.

All decay conditions give every memory the same starting stability. Emotional weighting is out of scope for paper 1.

## Hypotheses

There are four confirmatory tests, taken in a fixed order: P1 and P2 address the research question, and H1 and H2 address the mechanism. H3 and H4 are pre-specified but not confirmatory: H3 because its subset rule fired on the pre-commit counts, and H4 because no ablation threshold separates over-claiming from citing redundant memories. The decision procedure is defined under Planned analysis.

The smallest effect of interest is 2 percentage points of accuracy. Each confirmatory test has one of four outcomes:

- **Supported:** the lower bound is above zero and the upper bound is at least +2 points.
- **Supported, smaller than the smallest effect of interest:** the lower bound is above zero and the upper bound is below +2 points.
- **Falsified:** the upper bound is below +2 points and the lower bound is not above zero.
- **Inconclusive:** anything else.

### P1: Use-gated decay beats flat retrieval

- **Prediction:** condition 4 has higher answer accuracy than condition 1 on LoCoMo.
- **Rationale:** this is the research question. Strength weighting should help when the answer was discussed recently or used repeatedly. LoCoMo asks many questions about old details, and every evaluation happens at the last session's timestamp, which works against it. A loss is a plausible outcome and will be reported as such.
- **Test:** accuracy difference (condition 4 minus condition 1) on all confirmatory LoCoMo questions.

### P2: Reinforcement adds to recency

- **Prediction:** condition 4 has higher answer accuracy than condition 2 on LoCoMo.
- **Rationale:** if strength weighting helps only because newer is better, recency alone captures the gain.
- **Test:** as P1, with condition 2 in place of condition 1.

### H1: Use-gated beats dose-matched random reinforcement

- **Prediction:** condition 4 has higher answer accuracy than condition 3b on LoCoMo.
- **Rationale:** choosing which memories to reinforce by use should beat reinforcing the same number at random. If it doesn't, any gain comes from how much is reinforced, not which.
- **Test:** as P1, with condition 3b in place of condition 1.
- Condition 4 versus condition 3 (reinforcement as usually deployed, where reinforcing everything retrieved may create a rich-get-richer loop) is reported as exploratory.

### H2: Power-law beats exponential decay on old details

- **Prediction:** condition 5 beats condition 4 on questions whose evidence comes from early sessions.
- **Rationale:** after t = S the power-law curve stays higher than the exponential, so old memories stay retrievable longer. The curve also changes reinforcement, since the gain depends on 1 - R.
- **Early-session question:** a confirmatory LoCoMo question whose evidence turns all fall in the first third of that conversation's sessions (sessions 1 to ceil(n / 3) of n). Questions with evidence both inside and outside the first third, and questions with unresolvable evidence, are excluded. Pre-commit count: 467 questions (170 excluded as mixed, 7 as unresolvable).
- **Test:** accuracy difference (condition 5 minus condition 4) on the early-session subset, with condition 5 run at condition 4's selected grid point in each fold and run, so that only the curve differs. Condition 5 at its own selected grid points is reported as exploratory.

### H3: Decay helps when facts change and hurts when they don't (exploratory)

- **Status:** exploratory. The pre-commit counts gave 72 update questions, 49 stable-fact questions and 71 control questions, so the stable subset falls below the 50-question floor. The counts also showed a second problem: the stable-fact histories span only 9 to 11 days, with evidence 5 to 11 days before the question, while the update histories span 25 to 304 days (median 80). The contrast therefore mixes fact stability with evidence age measured in days, the unit S0 is tuned in. LongMemEval turns are also much longer than LoCoMo's (about 20% of replayed turns exceed 500 tokens), so the 1,500 token budget holds a few turns instead of about 30, and LoCoMo-tuned parameters meet a different retrieval regime. H3 is still analysed exactly as defined here.
- **Prediction:** condition 4 beats condition 1 on knowledge-update questions, but loses to it on questions about stable old facts.
- **Rationale:** strength weighting favours recent and frequently used information, which helps when facts are updated and hurts when an old fact is still true.
- **Update questions:** LongMemEval_S's knowledge-update questions, excluding abstention questions.
- **Stable old facts:** LongMemEval_S's single-session-user and single-session-assistant questions, excluding abstention questions, whose evidence sessions all fall in the first half of that question's history: a session is in the first half when its rank by date (ties keep file order, ranks start at 0) is below n / 2. Single-session-preference questions are excluded because their reference answers describe preferences rather than facts.
- **Control subset:** the same single-session types with all evidence in the second half, reported alongside because the stable subset is selected for old evidence and the update subset is not.
- **Subset sizes:** 72 update, 49 stable-fact and 71 control questions.
- **Analysis:** two accuracy differences (condition 4 minus condition 1), one per subset, with 95% question-level bootstrap intervals, read with the four outcomes above. Conditions 3, 3b and 5 are also reported.

### H4: Self-citation and memory use (descriptive)

- **Question:** how well do the model's citations match the memories its answers depend on?
- **Why descriptive:** LoCoMo restates facts, so a model can cite two memories that both hold the answer. Removing either alone changes nothing, and single-memory ablation then counts accurate citations as unneeded. No threshold on single-ablation precision separates that case from genuine over-claiming, so H4 reports estimates without a supported or falsified label.
- **Scope:** citations made while answering benchmark questions, at condition 4's held-out grid points, which is one retrieval regime. Replay-time citations are covered by the manipulation checks.
- **Estimates,** each with a 95% two-stage bootstrap interval (conversations, then answers):
  - single-ablation precision: the share of cited memories whose removal alone turns a correct answer incorrect, pooled over the sample;
  - all-cited flip rate: the share of answers that turn incorrect when all their cited memories are removed together;
  - placebo flip rate: the share of answers that turn incorrect when the same number of uncited retrieved memories, chosen at random, are removed together. It is the base rate for the all-cited flip rate.

## Planned analysis

### Metrics

- **Answer accuracy, primary:** the LLM judge, with a frozen prompt stored in the repo. The judge sees only the question, the reference answer and the model's answer, never the condition. The judge's sampling can't be fixed at temperature 0, so each distinct (question, answer) pair is judged once, the verdict is cached and reused, and all verdicts are published with the code so the results stay checkable after the judge model is retired. Failed, expired or refused judge requests are resubmitted once; any that still fail are reported and excluded pairwise from all conditions.
- **Judge validation:** 150 held-out answers sampled with a recorded seed, stratified by condition and LoCoMo category, hand-graded by the author blind to condition and to the judge's verdict, before any confirmatory analysis. Report raw agreement and Cohen's kappa with its interval, and note the single grader as a limitation.
  - If kappa is below 0.8, the judge prompt may be revised once, using the failed validation sample. That sample is then discarded, a fresh one is drawn, the revision is logged in the change log, every answer is re-judged and tuning is re-selected.
  - If the second validation also falls below 0.8, the hand-validated error rate is reported, token F1 becomes co-primary, and all judge-based results are labelled provisional.
- **Answer accuracy, secondary:** token F1 against the reference answers, computed with LoCoMo's own evaluation script (commit recorded), for comparison with earlier papers. LongMemEval results are not comparable with published LongMemEval numbers, which use the benchmark's own GPT-4o judge prompts.
- **Retrieval accuracy:** recall of LoCoMo's evidence turns among retrieved memories, over questions with resolvable evidence.

### Questions

- **Confirmatory LoCoMo questions:** all except the adversarial (unanswerable) category: 1,540 of 1,986. The release's numeric categories map as 1 multi-hop (282 questions), 2 temporal (321), 3 open-domain (96), 4 single-hop (841) and 5 adversarial (446). The mapping was checked against the data: 98% of category 1 questions cite more than one evidence turn against 5% of category 4; 77% of category 2 questions contain "when"; and category 5 questions carry `adversarial_answer` (2 of 446 also carry `answer`). Adversarial questions are reported separately as exploratory.
- **Evidence normalisation:** each evidence entry is split on whitespace, `;` and `,`; a stray `:` straight after `D` is removed; and leading zeros are stripped from both numbers. A question's evidence is unresolvable if it is empty or any normalised ID is not a turn ID. Seven confirmatory questions are unresolvable; they are excluded from the H2 subset and from retrieval recall, and remain in P1, P2 and H1.
- **Reference answers:** no reference answer is corrected. Items found to be wrong during hand grading are listed, and a sensitivity analysis without them is reported as exploratory.
- **LongMemEval:** abstention questions (IDs ending in `_abs`) are excluded everywhere.

### Runs and tuning

- **Folds:** 5-fold cross-validation over the 10 LoCoMo conversations (tune on 8, test on 2, rotating).
- **Runs:** three runs, each with its own recorded fold-assignment seed. The chat model runs at temperature 0, so a replay depends only on the conversation, condition and grid point. Each replay therefore runs once and is shared by all three runs and all folds, provided the smoke test confirms determinism (see Open questions). If it doesn't, each run replays separately. The runs replicate the tuning across fold assignments, not the model's sampling.
- **Grid:** conditions 2, 3, 3b, 4 and 5 share one grid: S0 in {1, 7, 30, 90, 365} days and w in {0.02, 0.05, 0.1, 0.25, 0.5}. In each fold and run, each condition picks the grid point with the highest pooled primary-metric accuracy over the training conversations' confirmatory questions. Ties go to the smaller w, then the larger S0. Condition 3b at each grid point is yoked to condition 4 at the same grid point.
- **Grid edges:** the corner w = 0.02 and S0 = 365 is effectively Flat, since w · R then varies by less than 0.002 within a LoCoMo conversation. Selections at that inert corner are reported as such. If more than half of a condition's 15 selections (5 folds × 3 runs) sit at the other extremes, w = 0.5 or S0 = 1, its results are flagged as edge-limited, meaning the grid may be too narrow.
- **Pooling:** within a run, every LoCoMo question is answered exactly once on held-out parameters. A question's score is its mean over the three runs.
- **Parameters for LongMemEval:** each condition uses the grid point with the highest pooled accuracy over all 10 LoCoMo conversations, with ties broken as above. LongMemEval is never used for tuning.
- **Sensitivity budgets:** the 500 and 3,000 token runs repeat replay and answering for every condition, reusing each fold's and run's grid choice from the 1,500 token runs.

### Decision procedure

- **Statistic:** for each confirmatory test, each conversation's mean accuracy difference over its test questions (each question already averaged over the three runs), then a t interval with 9 degrees of freedom over the 10 per-conversation differences, weighted equally. A two-stage paired bootstrap (conversations, then questions within them; percentile intervals; 10,000 resamples; recorded seed) is reported alongside as a descriptive interval, with the per-conversation differences and the number of conversations with a positive difference.
- **Fixed sequence:** P1, P2, H1 and H2 are tested in that order, each with a 95% interval. A test is confirmatory only if every test before it was supported, including supported but smaller than the smallest effect of interest. Once a test is not supported, it and every later test are reported as exploratory, with the same intervals. This controls the family-wise error rate at 5% without splitting it.
- **Expected power:** `scripts/power_sim.py` simulates the design with the per-conversation question counts. For P1, P2 and H1, the 95% procedure has an 80% chance of an interval above zero when the true effect is about 2 points (if the conditions disagree on 5% of questions) to about 5 points (if they disagree on 30%). For H2's 467 questions it is about 3 to 8 points. When the true effect is zero, it is falsified 20% to 84% of the time and otherwise inconclusive, depending on the disagreement rate. Effects near 2 points will therefore often be inconclusive; that is the honest size of the evidence from 10 conversations.
- **LongMemEval:** each question has its own history, so questions are independent units, and the bootstrap resamples questions.

### Manipulation checks

Reported per condition, conversation and run:

- the number of reinforcement events with non-zero gain, and the share of steps at which condition 4 cites the maximum of 5 memories;
- the share of memories with S > S0 at the snapshot;
- total log-stability growth at the snapshot, the sum over memories of ln(S / S0);
- the distribution of R at the snapshot;
- retrieved-set overlap with Flat, Recency and the other conditions;
- the number of drafts and answers that failed to parse;
- replay-time citations: the share of cited memories that share a session with an evidence turn of some later question, as a rough measure of whether citations track useful memories.

**Overlap** is the share of a condition's retrieved memories, summed over a test's questions, that also appear in the comparison condition's retrieved set for the same question, at the held-out selections.

**Interpretability rules:** a confirmatory test counts as diagnostic only if its check passes in at least 8 of the 10 conversations. Otherwise it is reported as not diagnostic, whatever its interval.

| Test | Check that must pass |
|---|---|
| P1 | Condition 4's overlap with Flat is at most 95%. If it fails, P1 is reported as "mechanism tuned to inert", not as falsified. |
| P2 | At least 5% of condition 4's memories have S > S0, and its overlap with Recency is at most 95%. |
| H1 | As P2, and the total log-stability growth of conditions 3b and 4 differs by at most 25%. |
| H2 | As P2, and the overlap of conditions 4 and 5 on the early-session subset is at most 95%. |

### H4 procedure

- **Sample:** 200 answers drawn with a recorded seed from condition 4's held-out answers in run 1, among confirmatory questions answered correctly with at least one citation.
- **Stability:** before ablating, rerun each sampled answer three times unchanged. If any rerun's verdict differs, the answer is unstable and is dropped from the sample; the number dropped is reported.
- **Ablation:** removed memories are taken out of the prompt with the other memories and their labels unchanged, and the budget is not backfilled. Each rerun is judged.

### Exploratory results

Everything outside the confirmatory tests is labelled exploratory and reported without multiple-comparison correction: per-category breakdowns; the 500 and 3,000 token budgets; condition 4 versus condition 3; condition 5 at its own selected grid points; any test that lost its place in the fixed sequence; H3 with all its conditions and subsets; H4; adversarial questions; the analysis without known-bad reference answers; the manipulation checks; for P1 and H2, the accuracy difference plotted against evidence age in days, as the most direct view of where decay helps or hurts.

### Answer key isolation and development data

- **Two views:** the loader returns a dialogue view (speaker, text, session timestamp, image caption, an opaque sequential ID) and a grading view (reference answers, categories, evidence). Only the evaluation harness receives the grading view.
- **LongMemEval:** `has_answer` is stripped from every turn (it marks 896 evidence turns), and session IDs are replaced by sequential integers before anything is stored. This matters because evidence session IDs carry an `answer_` prefix.
- **LoCoMo:** only each turn's `speaker`, `text` and `blip_caption` are loaded. The `img_url`, `query` and `re-download` turn fields, and the `observation`, `session_summary` and `event_summary` conversation fields, are never loaded.
- **Readers of the grading view:** only judging, grid selection, subset definition, H4 sampling and the post-run analysis of logs read it. A test enforces that list at the import boundary.
- **Permutation test:** at every fixed grid point, permuting every reference answer, category and evidence field leaves all replay logs, retrievals and prompts byte-identical.
- **Development data:** prompts, the judge prompt and all plumbing are developed only on LongMemEval_S questions outside the H3 subsets and the control subset, or on synthetic conversations. About a quarter of the sessions in the H3 histories also appear in development histories, but none of them is an evidence session.

### Compute and descoping

Estimated from `scripts/precommit_counts.py`, with replays shared across runs. Token figures are characters / 4 estimates. Draft prompts grow through each session, because they include the session so far: at LoCoMo drafting turns that context averages 409 tokens (95th percentile 919, maximum 1,451), and at LongMemEval drafting turns 1,225 tokens (95th percentile 3,248, maximum 19,142). Calls per second, peak VRAM and the GPU-day ceiling: [fill in from the smoke test before committing].

| Stage | Chat-model calls | Prompt tokens per call | Output tokens per call |
|---|---|---|---|
| LoCoMo replay drafts, conditions 4 and 5, 25 grid points (5,658 drafting turns) | 283,000 | about 2,150 on average, up to about 3,200 | up to about 160 |
| LoCoMo replay drafts at the 500 and 3,000 token budgets, conditions 4 and 5 plus condition 4 at 3b's selections | up to 102,000 | about 1,650 or 3,650 on average | up to about 160 |
| LoCoMo answers for tuning and held-out evaluation | 196,000 | about 1,750 | about 40 |
| LoCoMo answers at the 500 and 3,000 token budgets | up to 49,000 | about 750 or 3,250 | about 40 |
| LongMemEval replay drafts, conditions 4 and 5 plus condition 4 at 3b's point (93,345 drafting turns per pass) | up to 280,000 | about 3,000 on average, 95th percentile about 5,000, up to about 21,000 | up to about 160 |
| Total | about 910,000 | about 2.2 billion in all | about 0.1 billion in all |

Judge requests number up to about 250,000 before deduplication, under $200 at batch pricing.

**Descoping order:** if the smoke-test projection exceeds the GPU-day ceiling, first drop LongMemEval, since it serves only the exploratory H3: condition 5 on it first, then the rest of it. Then drop the 3,000 token budget, then the 500 token budget. The runs and the grid are never reduced.

### Reporting

Report every planned result, including those that contradict these hypotheses.

## Memory protocol

- **Retrieval by code, not the model:** for each cue, every eligible memory is scored as defined under Memory model, and the top memories that fit the token budget go into the prompt. The model never searches memory itself.
- **Turn-by-turn replay:** each conversation is replayed in order on the benchmark clock. Turns in the first session are stored without retrieval. For every later turn, the system retrieves from memories of earlier sessions only; the current session is the model's working context, not long-term memory, and every eligible memory has t > 0. The cue is the immediately preceding turn (for a session's first turn, the last turn of the previous session), and the cue's own memory is excluded.
- **Drafting:** in conditions 4 and 5, the model sees the retrieved memories, the current session so far (verbatim) and the speaker whose turn it drafts. It returns JSON with the draft first and then the labels of the memories it used. The schema caps the draft at 600 characters, so the citation list is always emitted, and allows 0 to 5 labels, restricted to those shown, using vLLM structured output. A response that fails to parse is retried once, then treated as an empty citation list and counted.
- **Storing and reinforcing:** the draft is discarded and the real turn is then stored as a new memory. Cited memories are reinforced in conditions 4 and 5, all retrieved memories in condition 3, and a matched random subset in condition 3b.
- **Answering:** the model returns JSON with the answer first (capped at 300 characters) and then the labels of the memories it used, with the same restrictions. A response that fails to parse is retried once, then counted as incorrect.
- **Frozen evaluation:** benchmark questions are answered against a frozen snapshot of memory taken after replay, using the question as the cue, with every memory eligible and no reinforcement, so question order can't affect results. Strength is computed at the timestamp of the conversation's last session for LoCoMo, and at each question's `question_date` for LongMemEval.
- **LongMemEval replay:** only the histories of questions in the two H3 subsets and the control subset are replayed. 211 of the 500 histories are not stored in date order, so sessions are replayed sorted by date, with ties keeping file order. 41 non-abstention questions have an evidence session dated after the question, so t is clamped at zero.
- **History spans:** S0 is tuned in days on LoCoMo, whose conversations span 167 to 293 days (median 239). LongMemEval's update histories span 25 to 304 days (median 80), and its single-session histories 1 to 11 days.

## Open questions

Pre-commit checks, to finish before committing as final:

1. **Smoke test.** Using only development data or synthetic prompts, with the exact quantised checkpoint: replay one whole development history in the real replay shape (draft-then-cite JSON with the caps above), recording the actual prompt size at every step; then run the largest prompts the plan contains, a full-context prompt the size of the largest LoCoMo conversation plus 15% and a LongMemEval draft prompt of about 21,000 tokens. Record the quantisation format, calls per second and peak VRAM.
2. **Determinism.** Replay the same development history a second time. Compare the citation sequence step by step and the final snapshot's stabilities. If the citations match on at least 99% of steps and at least 99% of memories end with the same S, replays are shared across runs as planned; otherwise each run replays separately, which roughly triples replay cost.
3. **Citation pilot.** From the same replay, report the share of drafting steps with at least one citation, the share with at least one citation that has non-zero gain, and the share that hit the 5-citation cap. If fewer than 20% of steps have a non-zero-gain citation, or more than half hit the cap, revise the drafting prompt using development data only and repeat the pilot. Rare citations would leave P2, H1 and H2 not diagnostic. Development histories are user-assistant chats, not conversations between two people like LoCoMo's, so the pilot is a floor check, not a forecast of LoCoMo citation rates.
4. **Ceiling.** Set the GPU-day ceiling, project the compute table against it, and descope before committing, not after.

## Change log

- 2026-11-29: initial draft.
- 2026-11-29: settled the open questions before committing: 5-fold cross-validation; temperature 0 with 3 runs and a paired bootstrap; LLM judge as primary metric with token F1 secondary; 1,500-token retrieval budget with 500 and 3,000 sensitivity checks and a fixed query instruction; a 200-answer ablation sample for H4. Added the memory protocol: retrieval by code, turn-by-turn replay, and a frozen snapshot for evaluation.
- 2026-11-30: before committing, defined a confirmatory test with support and falsification criteria for each hypothesis; defined the early-session subset (H2), the update and stable-fact subsets (H3), and citation need and precision (H4). Added the Memory model section: curves anchored at R = 0.9, a spacing-aware reinforcement rule, the retrieval score and the budget fill rule. Recast the recency condition as decay without reinforcement. Fixed the tuning grid, how LongMemEval borrows LoCoMo-tuned parameters, Bonferroni-corrected 98.75% intervals, the exclusion of adversarial questions, a minimum subset size, and the replay perspective and cue. Restricted H3 to LongMemEval_S and condition 4 versus condition 1. Named the judge model and settings, and added verdict caching and publication.
- 2026-11-30: revised after an independent review, still before committing. Added P1 (condition 4 versus Flat) and P2 (condition 4 versus Recency) as confirmatory tests of the research question. Added condition 3b, a dose-matched random-gated control, and retargeted H1 to condition 4 versus 3b. Replaced the two-way decision rules with supported, falsified and inconclusive outcomes using a smallest effect of interest of 2 points, and dropped H4's lower bound. Switched LoCoMo intervals to a two-stage conversation-then-question bootstrap at 99.17% (six tests), and defined a run as the full pipeline including tuning. Widened the grid to five values of S0 and w with an edge flag, and simplified the LongMemEval parameter rule. Widened H3's stable subset to two single-session types with a late-evidence control and a fallback to exploratory below 50 questions. Added manipulation checks with an interpretability rule, an H4 placebo ablation and pooled precision, judge validation with a kappa threshold, answer-key isolation for LongMemEval's `has_answer` and LoCoMo's summary fields, development-data rules, the memory text format, chronological prompt order, skip-and-continue budget filling, the LongMemEval clock and replay scope, renamed condition 6 a reference, and added pre-commit checks for data counts and throughput.
- 2026-11-30: filled in the pre-commit data counts, still before committing. Recorded both data files' sources and hashes, the LoCoMo category mapping and counts, the H2 subset size and the missing-evidence count. The H3 stable subset has 49 questions, so H3 became exploratory under its own rule, leaving five confirmatory tests at 99% intervals; the counts also showed that H3's subsets differ in evidence age. Ranked LongMemEval halves by session date after finding 211 histories out of date order, replayed sessions in date order, clamped t at zero for evidence dated after the question, listed the LoCoMo turn fields that are never loaded, and added the compute estimate. Moved LongMemEval to the front of the descoping order, since it now serves only an exploratory result.
- 2026-11-30: revised after a second independent review, still before committing. Made H4 descriptive (single-ablation precision, all-cited and placebo flip rates), because no ablation threshold separates over-claiming from redundant citations. Replaced Bonferroni over five tests with a fixed sequence (P1, P2, H1, H2) at 95%, decided by a t interval with 9 degrees of freedom over per-conversation differences, after a power simulation (`scripts/power_sim.py`) showed 99% intervals could not resolve effects near 2 points; the two-stage bootstrap became descriptive. Added a fourth outcome for intervals above zero but below 2 points. Changed replay to retrieve only from earlier sessions, with the current session as working context, so every citation can reinforce; matched condition 3b to condition 4's effective reinforcements; capped citations at 5 and drafts at 600 characters with a parse-failure rule. Defined H2 as condition 5 at condition 4's selected grid point. Made the three runs differ by fold-assignment seed with replays shared across them, subject to a determinism check. Consolidated the interpretability rules into a table, applied per conversation, adding a Flat-overlap rule for P1, a dose check for H1 and a 4-versus-5 overlap check for H2. Distinguished the inert grid corner from the edge flag. Added judge-validation outcomes for a revision and for a second failure, scoped the isolation test, stated the evidence normalisation and session rules, moved all counts into `scripts/precommit_counts.py` (H2 subset now 467), corrected the span and category figures, renamed the power-law exponent k to avoid a clash, stated that reinforcement results are conditional on a = 4, and rebuilt the compute table with token columns, the 3b yoke replays and a GPU-day ceiling to set.
- 2026-11-30: still before committing. Stated the outcome rules by interval bound. Added a citation pilot to the pre-commit checks, so rare earlier-session citations are caught before committing. Changed the determinism check to compare citation sequences and snapshot stabilities, which is what sharing replays depends on. Measured how draft prompts grow with the session so far and updated the compute table, and added the largest LongMemEval draft prompt to the smoke test.
