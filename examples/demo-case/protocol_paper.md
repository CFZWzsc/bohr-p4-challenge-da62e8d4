# Consecutive First-Order Kinetics Protocol (Illustrative Demo Fixture)

## Kinetic System & Reported Parameters
We analyze irreversible consecutive first-order decay A -> B -> C in an isothermal batch reactor on t in [0, 4.0] min starting from A0 = 1.0 mol/L, B(0) = 0.0 mol/L, and C(0) = 0.0 mol/L.
The manuscript specifies rate constants k1 = 0.8 min^-1 and k2 = 0.3 min^-1, integrated in Python 3.12 with uniform time step h = 0.02 min across T = 4.0 min.

## Analytical Bateman Reference at t = 4.0 min
From the closed-form Bateman solution at t = 4.0 min, the benchmark concentrations are conc_A = 0.0407622 mol/L, conc_B = 0.4166912 mol/L, and conc_C = 0.5425466 mol/L, while mass conservation requires mass_balance_err = 0.0 mol/L.
Pre-specified verification tolerances require absolute error within 0.005 mol/L for each species and 1e-6 mol/L for mass balance closure.

## Asset Availability Note
Raw HPLC chromatography traces and the original laboratory repository are not included in this synthetic verification fixture; only the two bundled candidate Python solvers are executed locally.
