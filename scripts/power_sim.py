"""Prospective power simulation for the confirmatory accuracy tests in HYPOTHESES.md.

Model: two conditions disagree on a share p of questions. Conversation c has a true accuracy
difference delta_c drawn from Normal(delta, tau). Within a conversation, each question is
discordant with probability p, and a discordant question favours the first condition with
probability (1 + delta_c / p) / 2. The decision statistic is a t interval with 9 degrees of
freedom over the 10 per-conversation mean differences (equal weights). The smallest effect of
interest is d = 2 points.

Outcomes: supported (interval above 0, upper bound at least d), supported but small (interval
above 0 and below d), falsified (upper bound below d, interval not above 0), inconclusive.

Usage: python -I scripts/power_sim.py
"""
import math
import random
import statistics as st

# Per-conversation question counts from scripts/precommit_counts.py.
CONFIRMATORY = [152, 81, 152, 199, 178, 123, 150, 191, 156, 158]
H2_SUBSET = [55, 34, 41, 47, 54, 35, 45, 62, 57, 37]
D = 0.02
SIMS = 4000
SEED = 20261130


def t_pdf(x, df):
    c = math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(df * math.pi)
    return c * (1 + x * x / df) ** (-(df + 1) / 2)


def t_cdf(x, df, steps=4000):
    # Simpson integration from 0 to |x|; symmetric distribution.
    a, b = 0.0, abs(x)
    h = (b - a) / steps
    s = t_pdf(a, df) + t_pdf(b, df)
    for i in range(1, steps):
        s += (4 if i % 2 else 2) * t_pdf(a + i * h, df)
    area = s * h / 3
    return 0.5 + area if x >= 0 else 0.5 - area


def t_quantile(prob, df):
    lo, hi = 0.0, 50.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < prob:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def simulate(counts, p, tau, delta, crit, rng):
    out = {"supported": 0, "supported_small": 0, "falsified": 0, "inconclusive": 0}
    for _ in range(SIMS):
        diffs = []
        for n in counts:
            dc = rng.gauss(delta, tau)
            q = min(1.0, max(0.0, (1 + dc / p) / 2))
            k = rng.binomialvariate(n, p)
            plus = rng.binomialvariate(k, q) if k else 0
            diffs.append((2 * plus - k) / n)
        m = st.mean(diffs)
        se = st.stdev(diffs) / math.sqrt(len(diffs))
        lo, hi = m - crit * se, m + crit * se
        if lo > 0:
            out["supported" if hi >= D else "supported_small"] += 1
        elif hi < D:
            out["falsified"] += 1
        else:
            out["inconclusive"] += 1
    return {k: v / SIMS for k, v in out.items()}


def main():
    rng = random.Random(SEED)
    crits = {"95%": t_quantile(0.975, 9), "99%": t_quantile(0.995, 9)}
    print("t(9) critical values:", {k: round(v, 3) for k, v in crits.items()})
    for name, counts in (("P1/P2/H1 (all confirmatory)", CONFIRMATORY), ("H2 (early subset)", H2_SUBSET)):
        print(f"\n== {name}, {sum(counts)} questions ==")
        print("level  p     tau   delta  supported  small  falsified  inconclusive")
        for level, crit in crits.items():
            for p in (0.05, 0.15, 0.30):
                for tau in (0.0, 0.01, 0.02):
                    for delta in (0.0, 0.02, 0.04):
                        r = simulate(counts, p, tau, delta, crit, rng)
                        print(f"{level:5}  {p:.2f}  {tau:.2f}  {delta:+.2f}  "
                              f"{r['supported']:9.2f}  {r['supported_small']:5.2f}  "
                              f"{r['falsified']:9.2f}  {r['inconclusive']:12.2f}")
        print("minimum detectable effect (80% chance the interval lies above zero):")
        for level, crit in crits.items():
            for p in (0.05, 0.15, 0.30):
                for tau in (0.0, 0.01, 0.02):
                    mde = None
                    for i in range(1, 61):
                        delta = i * 0.0025
                        r = simulate(counts, p, tau, delta, crit, rng)
                        if r["supported"] + r["supported_small"] >= 0.8:
                            mde = delta
                            break
                    print(f"  {level} p={p:.2f} tau={tau:.2f}: "
                          f"{'> 15 points' if mde is None else f'{mde * 100:.2f} points'}")


if __name__ == "__main__":
    main()
