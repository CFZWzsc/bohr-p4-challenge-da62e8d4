#!/usr/bin/env python3
"""First-order explicit Euler integrator for A -> B -> C with coarse repo default h=0.25 (demo fixture)."""

from __future__ import annotations

import argparse
import json


def integrate_euler(k1: float = 0.8, k2: float = 0.3, h: float = 0.25, T: float = 4.0) -> dict[str, float]:
    conc_a, conc_b, conc_c = 1.0, 0.0, 0.0
    steps = max(1, int(round(T / h)))
    for _ in range(steps):
        rate_ab = k1 * conc_a
        rate_bc = k2 * conc_b
        conc_a -= h * rate_ab
        conc_b += h * (rate_ab - rate_bc)
        conc_c += h * rate_bc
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
    cli = argparse.ArgumentParser(description="Explicit Euler kinetics solver")
    cli.add_argument("--k1", type=float, default=0.8)
    cli.add_argument("--k2", type=float, default=0.3)
    cli.add_argument("--h", type=float, default=0.25)
    cli.add_argument("--T", type=float, default=4.0)
    opts = cli.parse_args()
    print(json.dumps(integrate_euler(opts.k1, opts.k2, opts.h, opts.T)))


if __name__ == "__main__":
    main()
