"""Pre-registration counts for HYPOTHESES.md.

Reads only question types, evidence positions, timestamps and turn lengths from the
pinned data files; never runs a model. Usage:

    python -I scripts/precommit_counts.py data/locomo/locomo10.json data/longmemeval/longmemeval_s_cleaned.json

Rules (as stated in HYPOTHESES.md):
- LoCoMo sessions are the `session_N` keys that hold at least one turn; `session_N_date_time`
  keys without a matching session are ignored.
- Evidence normalisation: each evidence entry is split on whitespace, ';' and ','; a stray
  ':' straight after 'D' is removed; leading zeros are stripped from both numbers. A question's
  evidence is unresolvable if it is empty or any normalised ID is not a turn ID.
- LongMemEval "first half": a session's rank by date (ties keep file order) is below n / 2.
- Token counts are characters / 4, an approximation of the chat model's tokenizer.
"""
import json
import math
import re
import statistics as st
import sys
from collections import Counter
from datetime import datetime

CHARS_PER_TOKEN = 4


def normalise_evidence(entries):
    ids = []
    for entry in entries:
        for part in re.split(r"[\s;,]+", str(entry)):
            if not part:
                continue
            part = re.sub(r"^D:", "D", part)
            m = re.fullmatch(r"D(\d+):(\d+)", part)
            ids.append(f"D{int(m.group(1))}:{int(m.group(2))}" if m else part)
    return ids


def summary(xs):
    xs = sorted(xs)
    return f"min {xs[0]:.0f}, median {st.median(xs):.0f}, max {xs[-1]:.0f}"


def locomo_counts(path):
    with open(path, encoding="utf-8") as f:
        locomo = json.load(f)
    print("=== LoCoMo ===")
    cats = Counter()
    totals = Counter()
    per_conv_confirmatory, per_conv_h2 = [], []
    spans, drafting_turns, session_ctx_tokens = [], 0, []
    for c in locomo:
        conv = c["conversation"]
        sess = sorted(int(k.split("_")[1]) for k in conv
                      if re.fullmatch(r"session_\d+", k) and conv[k])
        n = len(sess)
        early = math.ceil(n / 3)
        dates = [datetime.strptime(conv[f"session_{s}_date_time"], "%I:%M %p on %d %B, %Y")
                 for s in sess]
        spans.append((dates[-1] - dates[0]).total_seconds() / 86400)
        dia = {t["dia_id"] for s in sess for t in conv[f"session_{s}"]}
        for s in sess[1:]:
            turns = conv[f"session_{s}"]
            drafting_turns += len(turns)
            running = 0
            for t in turns:
                session_ctx_tokens.append(running / CHARS_PER_TOKEN)
                running += len(t["speaker"]) + len(t["text"]) + 2
        conf = h2 = 0
        for q in c["qa"]:
            if q["category"] == 5:
                continue
            cats[q["category"]] += 1
            conf += 1
            ids = normalise_evidence(q.get("evidence") or [])
            if not ids or any(i not in dia for i in ids):
                totals["unresolvable"] += 1
                continue
            ev_sess = {int(i[1:].split(":")[0]) for i in ids}
            if all(s <= early for s in ev_sess):
                h2 += 1
            elif any(s <= early for s in ev_sess):
                totals["mixed"] += 1
        per_conv_confirmatory.append(conf)
        per_conv_h2.append(h2)
        print(f"{c['sample_id']}: {n} sessions, confirmatory {conf}, H2 {h2}")
    print("categories:", dict(sorted(cats.items())), "confirmatory total", sum(cats.values()))
    print("H2 subset", sum(per_conv_h2), "| mixed", totals["mixed"],
          "| unresolvable", totals["unresolvable"])
    print("per-conversation confirmatory:", per_conv_confirmatory)
    print("per-conversation H2:", per_conv_h2)
    print("spans (days):", summary(spans))
    print("drafting turns (sessions 2 onwards):", drafting_turns)
    ctx_sorted = sorted(session_ctx_tokens)
    p95 = ctx_sorted[int(0.95 * len(ctx_sorted))]
    print("current-session context tokens at drafting turns:", summary(session_ctx_tokens),
          f"mean {st.mean(session_ctx_tokens):.0f}, 95th percentile {p95:.0f}")


def longmemeval_counts(path):
    with open(path, encoding="utf-8") as f:
        lme = json.load(f)
    print("\n=== LongMemEval_S (cleaned) ===")
    fmt = "%Y/%m/%d (%a) %H:%M"
    subsets = {"update": [], "stable": [], "control": []}
    ctx_tokens = []
    for x in lme:
        if x["question_id"].endswith("_abs"):
            continue
        qt = x["question_type"]
        ids = x["haystack_session_ids"]
        dates = [datetime.strptime(d, fmt) for d in x["haystack_dates"]]
        order = sorted(range(len(ids)), key=lambda i: dates[i])
        rank = {ids[i]: r for r, i in enumerate(order)}
        pos = [rank[s] for s in x["answer_session_ids"]]
        n = len(ids)
        sessions_by_date = [x["haystack_sessions"][i] for i in order]
        drafting = sum(len(s) for s in sessions_by_date[1:])
        if qt == "knowledge-update":
            name = "update"
        elif qt in ("single-session-user", "single-session-assistant"):
            if all(p < n / 2 for p in pos):
                name = "stable"
            elif all(p >= n / 2 for p in pos):
                name = "control"
            else:
                continue
        else:
            continue
        subsets[name].append(drafting)
        for s in sessions_by_date[1:]:
            running = 0
            for t in s:
                ctx_tokens.append(running / CHARS_PER_TOKEN)
                running += len(t["role"]) + len(t["content"]) + 2
    for name, xs in subsets.items():
        print(f"{name}: {len(xs)} questions, {sum(xs)} drafting turns")
    ctx_sorted = sorted(ctx_tokens)
    p95 = ctx_sorted[int(0.95 * len(ctx_sorted))]
    print("current-session context tokens at drafting turns:", summary(ctx_tokens),
          f"mean {st.mean(ctx_tokens):.0f}, 95th percentile {p95:.0f}")


if __name__ == "__main__":
    locomo_counts(sys.argv[1])
    longmemeval_counts(sys.argv[2])
