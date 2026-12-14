"""Statistics without SciPy.

Everything here is either closed form or a deterministic resampling scheme, so the
numbers a run reports can be recomputed from the same data on any machine with numpy.
Each function returns the method name it actually used, which the caller copies into
result.json and the figure caption - the reported test is therefore never guessed.

Implemented: descriptive statistics, Student/Welch t, one-way ANOVA with eta squared,
Pearson and Spearman correlation, OLS with slope confidence interval, D'Agostino-Pearson
normality, Brown-Forsythe variance homogeneity, Holm correction, deterministic
permutation tests as a distribution-free fallback, and bootstrap confidence intervals.
"""

from __future__ import annotations

import math

try:
    import numpy as np
except Exception:  # pragma: no cover - numpy is a declared dependency
    np = None


MISSING = (None, "", "NA", "N/A", "na", "n/a", "null", "NULL", "NaN", "nan", "-", "--", "?")


# --------------------------------------------------------------- special funcs


def _betacf(a, b, x, max_iter=300, eps=3e-14):
    """Continued fraction for the incomplete beta function (Lentz's method)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a, b, x):
    """Regularised incomplete beta I_x(a,b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_sf_two_sided(t, df):
    """Two-sided p-value of Student's t."""
    if df is None or df <= 0 or not math.isfinite(t):
        return None
    x = df / (df + t * t)
    return max(0.0, min(1.0, betainc(df / 2.0, 0.5, x)))


def t_cdf(t, df):
    if df is None or df <= 0:
        return None
    if t >= 0:
        return 1.0 - 0.5 * t_sf_two_sided(t, df)
    return 0.5 * t_sf_two_sided(t, df)


def t_ppf(p, df):
    """Inverse Student-t CDF by bisection; accurate to ~1e-10, adequate for CIs."""
    if df is None or df <= 0:
        return None
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    lo, hi = -1e6, 1e6
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10:
            break
    return 0.5 * (lo + hi)


def _gammainc_upper_reg(a, x):
    """Regularised upper incomplete gamma Q(a,x)."""
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        # series for P(a,x)
        term = 1.0 / a
        total = term
        ap = a
        for _ in range(1000):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        p = total * math.exp(-x + a * math.log(x) - math.lgamma(a))
        return max(0.0, min(1.0, 1.0 - p))
    # continued fraction for Q(a,x)
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    q = math.exp(-x + a * math.log(x) - math.lgamma(a)) * h
    return max(0.0, min(1.0, q))


def chi2_sf(x, df):
    if df <= 0 or x <= 0:
        return 1.0
    return _gammainc_upper_reg(df / 2.0, x / 2.0)


def f_sf(f, d1, d2):
    if d1 <= 0 or d2 <= 0 or f <= 0 or not math.isfinite(f):
        return None
    x = d2 / (d2 + d1 * f)
    return max(0.0, min(1.0, betainc(d2 / 2.0, d1 / 2.0, x)))


# -------------------------------------------------------------------- helpers


def clean(values):
    """Drop missing-like entries and non-finite floats, keep order."""
    out = []
    for v in values:
        if v is None:
            continue
        if isinstance(v, str):
            if v.strip() in MISSING:
                continue
            try:
                fv = float(v.strip())
            except ValueError:
                out.append(v)
                continue
            if math.isfinite(fv):
                out.append(fv)
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            out.append(v)
            continue
        if math.isfinite(fv):
            out.append(fv)
    return out


def numeric(values, coerce=True):
    """Return a float array, or None when fewer than two usable numbers exist."""
    if np is None:
        return None
    vals = clean(values) if coerce else list(values)
    out = []
    for v in vals:
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            out.append(fv)
    if len(out) < 2:
        return None
    return np.asarray(out, dtype=float)


def _quantile(sorted_arr, q):
    n = len(sorted_arr)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_arr[0])
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return float(sorted_arr[lo] * (1.0 - frac) + sorted_arr[hi] * frac)


def describe(values):
    """Descriptive statistics plus the count of every dropped value.

    Returns None when the column has no usable number, so callers cannot silently
    report a mean of nothing.
    """
    raw = list(values) if values is not None else []
    cleaned = clean(raw)
    nums = []
    non_numeric = 0
    for v in cleaned:
        try:
            fv = float(v)
        except (TypeError, ValueError):
            non_numeric += 1
            continue
        if math.isfinite(fv):
            nums.append(fv)
    missing = len(raw) - len(cleaned)
    if not nums:
        return {
            "n": 0,
            "n_input": len(raw),
            "n_missing": missing,
            "n_non_numeric": non_numeric,
            "insufficient": True,
        }
    arr = np.asarray(nums, dtype=float) if np is not None else None
    n = len(nums)
    if arr is not None:
        mean = float(arr.mean())
        sd = float(arr.std(ddof=1)) if n > 1 else 0.0
        median = float(np.median(arr))
        q1 = float(np.quantile(arr, 0.25))
        q3 = float(np.quantile(arr, 0.75))
        vmin = float(arr.min())
        vmax = float(arr.max())
        if n > 2 and sd > 0:
            skew = float(((arr - mean) ** 3).mean() / sd ** 3)
            kurt = float(((arr - mean) ** 4).mean() / sd ** 4 - 3.0)
        else:
            skew = kurt = None
    else:  # pragma: no cover
        s = sorted(nums)
        mean = sum(s) / n
        sd = math.sqrt(sum((x - mean) ** 2 for x in s) / (n - 1)) if n > 1 else 0.0
        median, q1, q3 = _quantile(s, 0.5), _quantile(s, 0.25), _quantile(s, 0.75)
        vmin, vmax, skew, kurt = s[0], s[-1], None, None
    se = sd / math.sqrt(n) if n > 1 else None
    return {
        "n": n,
        "n_input": len(raw),
        "n_missing": missing,
        "n_non_numeric": non_numeric,
        "mean": mean,
        "sd": sd,
        "se": se,
        "ci95_mean": [mean - 1.96 * se, mean + 1.96 * se] if se else None,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "min": vmin,
        "max": vmax,
        "range": vmax - vmin,
        "skewness": skew,
        "excess_kurtosis": kurt,
        "insufficient": n < 2,
        "zero_variance": sd == 0.0,
    }


def _fences(arr):
    q1 = float(np.quantile(arr, 0.25))
    q3 = float(np.quantile(arr, 0.75))
    iqr = q3 - q1
    return q1 - 1.5 * iqr, q3 + 1.5 * iqr


def outliers_tukey(values):
    """Tukey fences. Counted and reported, never removed: removal is the user's call."""
    arr = numeric(values)
    if arr is None:
        return {"n_outliers": 0, "indices": [], "fences": None}
    lo, hi = _fences(arr)
    idx = [int(i) for i, v in enumerate(arr) if v < lo or v > hi]
    return {"n_outliers": len(idx), "indices": idx, "fences": [lo, hi]}


# ----------------------------------------------------------------------- tests


def two_group(a, b, label_a="A", label_b="B"):
    """Compare two independent groups; picks Welch by default, permutation when tiny/skewed."""
    xa, xb = numeric(a), numeric(b)
    if xa is None or xb is None or len(xa) < 2 or len(xb) < 2:
        return {
            "test": "none",
            "reason": "fewer than two usable values in at least one group",
            "p_value": None,
            "n_a": 0 if xa is None else len(xa),
            "n_b": 0 if xb is None else len(xb),
            "groups": [label_a, label_b],
        }
    na, nb = len(xa), len(xb)
    ma, mb = float(xa.mean()), float(xb.mean())
    va, vb = float(xa.var(ddof=1)), float(xb.var(ddof=1))
    result = {
        "groups": [label_a, label_b],
        "n_a": na,
        "n_b": nb,
        "mean_a": ma,
        "mean_b": mb,
        "mean_diff": ma - mb,
        "median_a": float(np.median(xa)),
        "median_b": float(np.median(xb)),
    }
    pooled_sd = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)) if (na + nb) > 2 else 0.0
    if pooled_sd > 0:
        result["hedges_g"] = (mb - ma) / pooled_sd * (1 - 3 / (4 * (na + nb) - 9))
    else:
        result["hedges_g"] = None
    if na < 3 or nb < 3 or (va == 0 and vb == 0):
        perm = _permutation_mean_diff(xa, xb, n_perm=9999)
        result.update({"test": "permutation (mean difference)", "p_value": perm["p_value"],
                       "reason": "a group has fewer than three values or zero variance, so a t approximation is not usable"})
        return result
    se = math.sqrt(va / na + vb / nb)
    if se == 0:
        result.update({"test": "none", "p_value": None, "reason": "zero standard error"})
        return result
    t = (mb - ma) / se
    df_num = (va / na + vb / nb) ** 2
    df_den = (va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)
    df = df_num / df_den if df_den > 0 else na + nb - 2
    p = t_sf_two_sided(t, df)
    result.update({
        "test": "Welch two-sample t-test",
        "statistic": t,
        "df": df,
        "p_value": p,
        "ci95_diff": [
            (mb - ma) - t_ppf(0.975, df) * se,
            (mb - ma) + t_ppf(0.975, df) * se,
        ],
    })
    return result


def _permutation_mean_diff(xa, xb, n_perm=4999, seed=20260101):
    """Deterministic two-sided permutation test on the difference of means."""
    rng = np.random.default_rng(seed)
    obs = abs(float(xb.mean()) - float(xa.mean()))
    pooled = np.concatenate([xa, xb])
    na = len(xa)
    count = 0
    for _ in range(n_perm):
        perm = rng.permutation(pooled)
        diff = abs(float(perm[na:].mean()) - float(perm[:na].mean()))
        if diff >= obs - 1e-12:
            count += 1
    return {"p_value": (count + 1) / (n_perm + 1), "n_perm": n_perm, "observed": obs}


def anova(groups):
    """One-way ANOVA over {label: values}; falls back to a permutation F test."""
    prepared = []
    for label, values in groups.items():
        arr = numeric(values)
        if arr is not None:
            prepared.append((label, arr))
    if len(prepared) < 2:
        return {"test": "none", "reason": "fewer than two groups with usable data", "p_value": None}
    ns = [len(a) for _, a in prepared]
    grand = float(np.concatenate([a for _, a in prepared]).mean())
    ss_between = sum(len(a) * (float(a.mean()) - grand) ** 2 for _, a in prepared)
    ss_within = sum(float(((a - a.mean()) ** 2).sum()) for _, a in prepared)
    df_b = len(prepared) - 1
    df_w = sum(ns) - len(prepared)
    if df_w <= 0 or ss_within <= 0:
        return {
            "test": "none",
            "reason": "no within-group variance to test against",
            "p_value": None,
            "groups": [l for l, _ in prepared],
            "n_groups": len(prepared),
        }
    ms_b = ss_between / df_b
    ms_w = ss_within / df_w
    f = ms_b / ms_w
    p = f_sf(f, df_b, df_w)
    eta2 = ss_between / (ss_between + ss_within)
    use_perm = min(ns) < 3
    result = {
        "test": "one-way ANOVA",
        "statistic": f,
        "df_between": df_b,
        "df_within": df_w,
        "p_value": p,
        "eta_squared": eta2,
        "omega_squared": (ss_between - df_b * ms_w) / (ss_between + ss_within + ms_w),
        "groups": [l for l, _ in prepared],
        "n_groups": len(prepared),
        "group_n": {l: int(len(a)) for l, a in prepared},
    }
    if use_perm:
        rng = np.random.default_rng(20260102)
        pooled = np.concatenate([a for _, a in prepared])
        obs = f
        count = 0
        n_perm = 1999
        for _ in range(n_perm):
            perm = rng.permutation(pooled)
            start = 0
            pieces = []
            for n in ns:
                pieces.append(perm[start:start + n])
                start += n
            g2 = float(np.concatenate(pieces).mean())
            ssb = sum(n * (float(pc.mean()) - g2) ** 2 for n, pc in zip(ns, pieces))
            ssw = sum(float(((pc - pc.mean()) ** 2).sum()) for pc in pieces)
            if ssw <= 0:
                continue
            fv = (ssb / df_b) / (ssw / df_w)
            if fv >= obs - 1e-12:
                count += 1
        result["permutation_p"] = (count + 1) / (n_perm + 1)
        result["test"] = "one-way ANOVA (permutation p, small groups)"
        result["p_value_asymptotic"] = result["p_value"]
        result["p_value"] = result["permutation_p"]
    return result


def pearson(x, y):
    xa, ya = numeric(x), numeric(y)
    if xa is None or ya is None:
        return {"r": None, "p_value": None, "n": 0, "reason": "insufficient numeric pairs"}
    n = min(len(xa), len(ya))
    if n < 3:
        return {"r": None, "p_value": None, "n": n, "reason": "fewer than three pairs"}
    if float(xa.std()) == 0 or float(ya.std()) == 0:
        return {"r": None, "p_value": None, "n": n, "reason": "a variable has zero variance"}
    r = float(np.corrcoef(xa[:n], ya[:n])[0, 1])
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return {"r": r, "p_value": 0.0, "n": n, "test": "Pearson r"}
    t = r * math.sqrt((n - 2) / (1 - r * r))
    p = t_sf_two_sided(t, n - 2)
    return {"r": r, "p_value": p, "n": n, "df": n - 2, "test": "Pearson r", "r_squared": r * r}


def spearman(x, y):
    xa, ya = numeric(x), numeric(y)
    if xa is None or ya is None:
        return {"rho": None, "p_value": None, "n": 0}
    n = min(len(xa), len(ya))
    if n < 3:
        return {"rho": None, "p_value": None, "n": n, "reason": "fewer than three pairs"}

    def ranks(v):
        order = np.argsort(v, kind="mergesort")
        r = np.empty(len(v), dtype=float)
        r[order] = np.arange(1, len(v) + 1, dtype=float)
        # average ties
        sv = v[order]
        i = 0
        while i < len(sv):
            j = i
            while j + 1 < len(sv) and sv[j + 1] == sv[i]:
                j += 1
            if j > i:
                avg = (i + j + 2) / 2.0
                r[order[i:j + 1]] = avg
            i = j + 1
        return r

    rx, ry = ranks(xa[:n]), ranks(ya[:n])
    if float(rx.std()) == 0 or float(ry.std()) == 0:
        return {"rho": None, "p_value": None, "n": n, "reason": "a variable has zero variance"}
    rho = float(np.corrcoef(rx, ry)[0, 1])
    rho = max(-1.0, min(1.0, rho))
    if abs(rho) >= 1.0:
        return {"rho": rho, "p_value": 0.0, "n": n, "test": "Spearman rho"}
    t = rho * math.sqrt((n - 2) / (1 - rho * rho))
    return {"rho": rho, "p_value": t_sf_two_sided(t, n - 2), "n": n, "test": "Spearman rho"}


def ols(x, y):
    """Ordinary least squares with slope CI and a 95% band for plotting."""
    xa, ya = numeric(x), numeric(y)
    if xa is None or ya is None:
        return {"slope": None, "reason": "insufficient numeric pairs"}
    n = min(len(xa), len(ya))
    if n < 3:
        return {"slope": None, "n": n, "reason": "fewer than three points"}
    xv, yv = xa[:n], ya[:n]
    if float(xv.std()) == 0:
        return {"slope": None, "n": n, "reason": "predictor has zero variance"}
    xbar, ybar = float(xv.mean()), float(yv.mean())
    sxx = float(((xv - xbar) ** 2).sum())
    sxy = float(((xv - xbar) * (yv - ybar)).sum())
    slope = sxy / sxx
    intercept = ybar - slope * xbar
    fitted = intercept + slope * xv
    resid = yv - fitted
    ss_res = float((resid ** 2).sum())
    ss_tot = float(((yv - ybar) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else None
    df = n - 2
    mse = ss_res / df if df > 0 else None
    out = {
        "slope": slope,
        "intercept": intercept,
        "r_squared": r2,
        "n": n,
        "residual_sd": math.sqrt(mse) if mse is not None else None,
    }
    if mse is not None and mse > 0 and sxx > 0:
        se_slope = math.sqrt(mse / sxx)
        tcrit = t_ppf(0.975, df)
        out["slope_se"] = se_slope
        out["slope_ci95"] = [slope - tcrit * se_slope, slope + tcrit * se_slope]
        out["slope_p"] = t_sf_two_sided(slope / se_slope, df)
        # 95% band over a grid, using the textbook mean-response formula
        grid = np.linspace(float(xv.min()), float(xv.max()), 60)
        band_lo, band_hi = [], []
        for gx in grid:
            se_fit = math.sqrt(mse * (1.0 / n + (gx - xbar) ** 2 / sxx))
            band_lo.append(float(intercept + slope * gx - tcrit * se_fit))
            band_hi.append(float(intercept + slope * gx + tcrit * se_fit))
        out["band"] = {"x": [float(g) for g in grid], "lo": band_lo, "hi": band_hi}
        out["band_kind"] = "95% confidence band for the mean response"
    return out


# ------------------------------------------------------------------ diagnostics


def d_agostino_k2(values):
    """D'Agostino-Pearson omnibus normality test (needs n >= 8)."""
    arr = numeric(values)
    if arr is None or len(arr) < 8:
        return {"test": "D'Agostino-Pearson K2", "p_value": None, "usable": False,
                "reason": "fewer than eight observations"}
    n = len(arr)
    m2 = float(((arr - arr.mean()) ** 2).mean())
    if m2 <= 0:
        return {"test": "D'Agostino-Pearson K2", "p_value": None, "usable": False,
                "reason": "zero variance"}
    g1 = float(((arr - arr.mean()) ** 3).mean()) / m2 ** 1.5
    g2 = float(((arr - arr.mean()) ** 4).mean()) / m2 ** 2 - 3.0  # excess kurtosis
    # skewness -> Z1
    y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2)))
    beta2 = (3.0 * (n * n + 27 * n - 70) * (n + 1) * (n + 3)) / ((n - 2) * (n + 5) * (n + 7) * (n + 9))
    w2 = -1.0 + math.sqrt(2.0 * (beta2 - 1.0))
    if w2 <= 0:
        return {"test": "D'Agostino-Pearson K2", "p_value": None, "usable": False,
                "reason": "transformation undefined at this n"}
    delta = 1.0 / math.sqrt(0.5 * math.log(w2))
    alpha = math.sqrt(2.0 / (w2 - 1.0))
    z1 = delta * math.asinh(y / alpha)
    # kurtosis -> Z2
    b2 = g2 + 3.0
    e_b2 = 3.0 * (n - 1) / (n + 1)
    var_b2 = (24.0 * n * (n - 2) * (n - 3)) / ((n + 1) ** 2 * (n + 3) * (n + 5))
    x = (b2 - e_b2) / math.sqrt(var_b2)
    sqrt_b1 = (6.0 * (n * n - 5 * n + 2) / ((n + 7) * (n + 9))) * math.sqrt(
        (6.0 * (n + 3) * (n + 5)) / (n * (n - 2) * (n - 3))
    )
    a = 6.0 + (8.0 / sqrt_b1) * (2.0 / sqrt_b1 + math.sqrt(1.0 + 4.0 / (sqrt_b1 ** 2)))
    base = (1.0 - 2.0 / a) / (1.0 + x * math.sqrt(2.0 / (a - 4.0)))
    if base <= 0:
        return {"test": "D'Agostino-Pearson K2", "p_value": None, "usable": False,
                "reason": "transformation undefined for this kurtosis"}
    z2 = (1.0 - 2.0 / (9.0 * a) - base ** (1.0 / 3.0)) / math.sqrt(2.0 / (9.0 * a))
    k2 = z1 * z1 + z2 * z2
    p = chi2_sf(k2, 2)
    return {
        "test": "D'Agostino-Pearson K2",
        "statistic": k2,
        "p_value": p,
        "usable": True,
        "skewness_z": z1,
        "kurtosis_z": z2,
        "n": n,
        "interpretation": "no evidence against normality" if (p or 0) >= 0.05 else "distribution departs from normality",
    }


def brown_forsythe(groups):
    """Median-centred Levene test: robust homogeneity of variance across groups."""
    prepared = [(label, numeric(v)) for label, v in groups.items()]
    prepared = [(label, a) for label, a in prepared if a is not None and len(a) >= 2]
    if len(prepared) < 2:
        return {"test": "Brown-Forsythe", "p_value": None, "usable": False,
                "reason": "fewer than two groups"}
    zs = [np.abs(a - np.median(a)) for _, a in prepared]
    grand = float(np.concatenate(zs).mean())
    ss_b = sum(len(z) * (float(z.mean()) - grand) ** 2 for z in zs)
    ss_w = sum(float(((z - z.mean()) ** 2).sum()) for z in zs)
    df_b = len(zs) - 1
    df_w = sum(len(z) for z in zs) - len(zs)
    if ss_w <= 0 or df_w <= 0:
        return {"test": "Brown-Forsythe", "p_value": None, "usable": False,
                "reason": "zero within-group spread of absolute deviations"}
    f = (ss_b / df_b) / (ss_w / df_w)
    return {
        "test": "Brown-Forsythe",
        "statistic": f,
        "df_between": df_b,
        "df_within": df_w,
        "p_value": f_sf(f, df_b, df_w),
        "usable": True,
        "interpretation": "variances are not demonstrably different" if (f_sf(f, df_b, df_w) or 1) >= 0.05 else "variances differ between groups",
    }


def holm(p_values):
    """Holm-Bonferroni step-down adjustment; returns adjusted values in input order."""
    idx = [i for i, p in enumerate(p_values) if p is not None]
    valid = sorted(((p_values[i], i) for i in idx), key=lambda t: t[0])
    m = len(valid)
    adjusted = [None] * len(p_values)
    running = 0.0
    for rank, (p, i) in enumerate(valid):
        val = min(1.0, (m - rank) * p)
        running = max(running, val)
        adjusted[i] = running
    return adjusted


def bootstrap_ci(values, stat="mean", n_boot=2000, seed=20260103):
    """Deterministic percentile bootstrap; used when a closed-form CI is unavailable."""
    arr = numeric(values)
    if arr is None or len(arr) < 3:
        return None
    rng = np.random.default_rng(seed)
    n = len(arr)
    draws = np.empty(n_boot, dtype=float)
    for i in range(n_boot):
        sample = arr[rng.integers(0, n, n)]
        draws[i] = float(sample.mean()) if stat == "mean" else float(np.median(sample))
    return {
        "statistic": stat,
        "estimate": float(arr.mean()) if stat == "mean" else float(np.median(arr)),
        "ci95": [float(np.quantile(draws, 0.025)), float(np.quantile(draws, 0.975))],
        "n_boot": n_boot,
        "method": "percentile bootstrap, fixed seed %d" % seed,
    }


def pearson_matrix(frame, columns):
    """Pairwise Pearson r over the given numeric columns, plus the pairwise n."""
    k = len(columns)
    r = [[None] * k for _ in range(k)]
    n = [[0] * k for _ in range(k)]
    cols = []
    for name in columns:
        try:
            values = frame[name]
        except (KeyError, TypeError):
            values = []
        cols.append(list(values) if not isinstance(values, list) else values)
    for i in range(k):
        for j in range(i, k):
            res = pearson(cols[i], cols[j])
            r[i][j] = r[j][i] = res.get("r")
            n[i][j] = n[j][i] = res.get("n", 0)
    return {"columns": list(columns), "r": r, "n": n}
