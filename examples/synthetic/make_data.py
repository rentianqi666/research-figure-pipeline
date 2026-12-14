"""Regenerate the synthetic example data. Deterministic: fixed seed, no network.

The two files it writes exercise the paths the pipeline claims to handle:

  data_smoke.csv  clean wide table: one categorical group, one measure with a unit,
                  one covariate and a second grouping column
  data_long.csv   deliberately awkward: long format, Chinese headers, a datetime column,
                  missing cells, one exact duplicate row, and a treatment with n = 2

Nothing here is real experimental data, and those files are labelled synthetic wherever
they are referenced.
"""

from __future__ import annotations

import csv
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RNG = np.random.default_rng(20260101)


def write_smoke(path):
    rows = [["treatment", "response (mg/L)", "body_mass_g", "site"]]
    plan = [("control", 10.0, 0.0), ("low-dose", 10.0, 1.6), ("high-dose", 10.0, 3.1)]
    for name, base, effect in plan:
        for _ in range(30):
            mass = float(RNG.normal(250, 25))
            value = base + effect + 0.012 * (mass - 250) + float(RNG.normal(0, 1.1))
            site = "A" if RNG.random() < 0.5 else "B"
            rows.append([name, round(value, 3), round(mass, 1), site])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)
    return len(rows) - 1


def write_long(path):
    header = ["\u6837\u54c1\u7f16\u53f7", "\u91c7\u96c6\u65e5\u671f",
              "\u5904\u7406\u7ec4", "\u6d53\u5ea6 (mg/L)",
              "\u6e29\u5ea6\uff08\u2103\uff09", "\u5907\u6ce8"]
    rows = [header]
    # a treatment with only two observations, to exercise the "n < 3, refuse the test" path
    plan = [("\u5bf9\u7167", 12.0, 0.0, 9), ("\u4f4e\u5242\u91cf", 12.0, 2.2, 9),
            ("\u9ad8\u5242\u91cf", 12.0, 4.4, 2)]
    day = 0
    for name, base, effect, n in plan:
        for i in range(n):
            day += 1
            value = base + effect + float(RNG.normal(0, 0.9))
            if name == "\u9ad8\u5242\u91cf" and i == 1:
                value_text = ""                      # one missing measurement
            elif name == "\u4f4e\u5242\u91cf" and i == 3:
                value_text = "NA"                    # missing written as a sentinel
            else:
                value_text = "%.2f" % value
            temp = "%.1f" % (21.0 + RNG.normal(0, 1.2))
            rows.append(["S%03d" % day, "2024-03-%02d" % min(28, day),
                         name, value_text, temp, ""])
    rows.append(list(rows[1]))                       # one exact duplicate row
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)
    return len(rows) - 1


def main():
    n_smoke = write_smoke(os.path.join(HERE, "data_smoke.csv"))
    n_long = write_long(os.path.join(HERE, "data_long.csv"))
    print("wrote data_smoke.csv (%d rows) and data_long.csv (%d rows)" % (n_smoke, n_long))


if __name__ == "__main__":
    main()
