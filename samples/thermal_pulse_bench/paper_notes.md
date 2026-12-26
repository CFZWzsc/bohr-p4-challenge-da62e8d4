# Synthetic Paper Excerpt: Nonlinear Radiative-Convective Thermal Relaxation

## Section 2. Governing Model and Numerical Setup

We study the one-dimensional lumped thermal relaxation ODE with cubic radiative damping:

`dT/dt = -kappa * (T - T_env) - beta * (T - T_env)^3`

In the benchmark configuration (Section 2.3), the paper specifies:
- linear cooling coefficient `kappa = 0.35 s^-1`
- cubic damping coefficient `beta = 0.02 K^-2 s^-1`
- initial excess temperature `T0 = 8.0 K` with ambient `T_env = 0.0 K`
- simulation horizon `t_end = 5.0 s`
- integration scheme: classical 4th-order Runge-Kutta (RK4) with fixed time step `dt = 0.05 s`
- random seed: not applicable / not reported in the manuscript (deterministic ODE)

## Section 4. Table 1 — Reference Benchmark Metrics

| Metric | Reference Value | Unit | Notes |
| :--- | ---: | :--- | :--- |
| `T_final` | `0.651968` | K | Temperature at `t = 5.0 s` |
| `integrated_energy` | `11.170651` | K*s | Trapezoidal integral of `T(t)` over `[0, 5.0]` |
| `half_life_t` | `0.710606` | s | Interpolated time when `T(t) = 0.5 * T0` |
| `initial_decay_rate` | `-13.040000` | K/s | Derivative `dT/dt` at `t = 0.0 s` |
| `thermocouple_lab_rmse` | `0.041000` | K | RMSE against physical lab file `lab_thermocouple_2025.csv` |

## Section 5. Data and Code Availability Note

The original physical thermocouple recordings (`lab_thermocouple_2025.csv`) and the upstream authors' private Git repository commit are not bundled in this verification package. Any synthetic run here validates only the bundled numerical implementations against Table 1 and does not constitute a physical experiment or original-author execution.
