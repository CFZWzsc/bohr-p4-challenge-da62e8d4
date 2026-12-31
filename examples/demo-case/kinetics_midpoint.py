#!/usr/bin/env python3
"""Second-order midpoint integrator for A -> B -> C consecutive kinetics (demo fixture)."""

from __future__ import annotations

import argparse
import json


def integrate_midpoint(k1: float = 0.8, k2: float = 0.3, h: float = 0.02, T: float = 4.0) -> dict[str, float]:
    conc_a, conc_b, conc_c = 1.0, 0.0, 0.0
    steps = max(1, int(round(T / h)))
    for _ in range(steps):
        da1 = -k1 * conc_a
        db1 = k1 * conc_a - k2 * conc_b

        mid_a = conc_a + 0.5 * h * da1
        mid_b = conc_b + 0.5 * h * db1

        conc_a += h * (-k1 * mid_a)
        conc_b += h * (k1 * mid_a - k2 * mid_b)
        conc_c += h * (k2 * mid_b)
    return {
        "k1": k1,
        "k2": k2,
        "h": h,
        "T": T,
        "conc_A": round(conc_a, 10),
        "conc_B": round(conc_b, 10),
        "conc_C": round(conc_c, 10),
        "mass_balance_err": round((conc_a + conc_b + conc_c) - 1.0, 12),
    }


def main() -> None:
    cli = argparse.ArgumentParser(description="Midpoint kinetics solver")
    cli.add_argument("--k1", type=float, default=0.8)
    cli.add_argument("--k2", type=float, default=0.3)
    cli.add_argument("--h", type=float, default=0.02)
    cli.add_argument("--T", type=float, default=4.0)
    opts = cli.parse_args()
    print(json.dumps(integrate_midpoint(opts.k1, opts.k2, opts.h, opts.T)))


if __name__ == "__main__":
    main()
