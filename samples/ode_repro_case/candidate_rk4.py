#!/usr/bin/env python3
"""Candidate 1: Classical RK4 integrator aligned with manuscript dt=0.01."""
import json

dt = 0.01
t_end = 5.0
gamma = 0.2
omega0 = 2.0
seed = 0


def integrate_rk4() -> dict:
    x, v = 1.0, 0.0
    n_steps = int(round(t_end / dt))
    for _ in range(n_steps):
        k1x, k1v = v, -2.0 * gamma * v - (omega0 ** 2) * x
        k2x, k2v = v + 0.5 * dt * k1v, -2.0 * gamma * (v + 0.5 * dt * k1v) - (omega0 ** 2) * (x + 0.5 * dt * k1x)
        k3x, k3v = v + 0.5 * dt * k2v, -2.0 * gamma * (v + 0.5 * dt * k2v) - (omega0 ** 2) * (x + 0.5 * dt * k2x)
        k4x, k4v = v + dt * k3v, -2.0 * gamma * (v + dt * k3v) - (omega0 ** 2) * (x + dt * k3x)
        x += (dt / 6.0) * (k1x + 2.0 * k2x + 2.0 * k3x + k4x)
        v += (dt / 6.0) * (k1v + 2.0 * k2v + 2.0 * k3v + k4v)
    energy = 0.5 * v * v + 0.5 * (omega0 ** 2) * x * x
    return {"final_x": round(x, 6), "final_energy": round(energy, 6)}


if __name__ == "__main__":
    print(json.dumps(integrate_rk4()))
