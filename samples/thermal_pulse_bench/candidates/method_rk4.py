#!/usr/bin/env python3
"""Candidate Method A: 4th-order Runge-Kutta solver for nonlinear thermal relaxation."""

from __future__ import annotations

import argparse
import json


def cooling_rhs(temp: float, kappa: float, beta: float, t_env: float) -> float:
    delta = temp - t_env
    return -kappa * delta - beta * (delta ** 3)


def integrate_rk4(t0: float, dt: float, t_end: float, kappa: float, beta: float, t_env: float) -> dict[str, float]:
    n_steps = int(round(t_end / dt))
    temp = t0
    area = 0.0
    half_target = t_env + 0.5 * (t0 - t_env)
    half_time = -1.0
    init_rate = cooling_rhs(temp, kappa, beta, t_env)

    for step in range(n_steps):
        cur_t = step * dt
        prev_temp = temp
        k1 = cooling_rhs(temp, kappa, beta, t_env)
        k2 = cooling_rhs(temp + 0.5 * dt * k1, kappa, beta, t_env)
        k3 = cooling_rhs(temp + 0.5 * dt * k2, kappa, beta, t_env)
        k4 = cooling_rhs(temp + dt * k3, kappa, beta, t_env)
        temp = temp + (dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        area += 0.5 * (prev_temp + temp) * dt
        if half_time < 0.0 and temp <= half_target:
            frac = (prev_temp - half_target) / max(prev_temp - temp, 1e-15)
            half_time = cur_t + frac * dt

    return {
        "T_final": round(temp, 6),
        "integrated_energy": round(area, 6),
        "half_life_t": round(half_time, 6),
        "initial_decay_rate": round(init_rate, 6),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="RK4 thermal relaxation candidate solver")
    ap.add_argument("--dt", type=float, default=0.05)
    ap.add_argument("--kappa", type=float, default=0.35)
    ap.add_argument("--beta", type=float, default=0.02)
    ap.add_argument("--t0", type=float, default=8.0)
    ap.add_argument("--t-env", type=float, default=0.0)
    ap.add_argument("--t-end", type=float, default=5.0)
    args = ap.parse_args()

    metrics = integrate_rk4(args.t0, args.dt, args.t_end, args.kappa, args.beta, args.t_env)
    payload = {
        "method": "rk4_paper_aligned",
        "params": {
            "dt": args.dt,
            "kappa": args.kappa,
            "beta": args.beta,
            "T0": args.t0,
            "T_env": args.t_env,
            "t_end": args.t_end,
        },
        "metrics": metrics,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
