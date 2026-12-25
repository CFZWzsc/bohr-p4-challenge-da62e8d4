#!/usr/bin/env python3
"""Candidate 2: Explicit Euler integrator with mismatched coarse step dt=0.1."""
import json

dt = 0.1
t_end = 5.0
gamma = 0.2
omega0 = 2.0
seed = 0


def integrate_euler() -> dict:
    x, v = 1.0, 0.0
    n_steps = int(round(t_end / dt))
    for _ in range(n_steps):
        acc = -2.0 * gamma * v - (omega0 ** 2) * x
        x += dt * v
        v += dt * acc
    energy = 0.5 * v * v + 0.5 * (omega0 ** 2) * x * x
    return {"final_x": round(x, 6), "final_energy": round(energy, 6)}


if __name__ == "__main__":
    print(json.dumps(integrate_euler()))
