# Manuscript Excerpt — Damped Harmonic Oscillator Benchmark (Synthetic Study)

## Governing Equation & Declared Parameters
We integrate the linear damped oscillator `x'' + 2 * gamma * x' + omega0^2 * x = 0` from initial state `x(0) = 1.0`, `v(0) = 0.0` using fourth-order Runge-Kutta (`RK4`) with `dt = 0.01`, `t_end = 5.0`, `gamma = 0.2`, `omega0 = 2.0`, and `seed = 0` under Python 3.11.

## Reported Target Metrics at `t = 5.0`
- `final_x = -0.336852` (pre-registered tolerance `0.005`)
- `final_energy = 0.295644` (pre-registered tolerance `0.005`)

## Asset Disclosure
The original dataset and author repository from the companion physical pendulum experiment are unavailable in this synthetic verification bundle; only the two candidate ODE integrators are supplied for method comparison.
