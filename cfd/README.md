# BeyondContact CFD

OpenFOAM simulations of turbulent round jets, with Python tools for velocity-profile analysis and comparison with experimental measurements.

## Cases

| Directory | Description |
|-----------|-------------|
| `steady_state/` | Steady free jet with field export and analytical model fitting |
| `nozzle_steady_state/` | Steady jet through a converging nozzle, with pressure-drop analysis |
| `transient_state/` | Transient free jet with centerline velocity probes |
| `env/` | Python environment and Ubuntu setup helper |

All cases use a 5° axisymmetric wedge and the standard k–ε turbulence model. Each case contains initial conditions (`0/`), physical properties (`constant/`), solver settings (`system/`), and a `run.sh` script.

## Setup

On Ubuntu, the only prerequisite is [Miniconda](https://docs.conda.io/projects/conda/en/stable/user-guide/install/linux.html), with `conda` available in your terminal. From `cfd/`, run:

```bash
cd env
bash setup_env.sh
conda activate beyond-contact
cd ..
```

The setup script installs OpenFOAM 14, creates or updates the Python environment, and configures OpenFOAM to load when the environment is activated.

## Run a simulation

Run each case's `run.sh` from its own directory. For the complete steady-state pipeline (mesh, simulation, and export), starting in `cfd/`:

```bash
cd steady_state
bash run.sh --all --U0 30.5 --d0 0.0317 --end 1 --prefix nozzle
bash run.sh --view  # Opens ParaView.
```

Use `--mesh` or `--sim` to run a single stage. Free-jet options are `--U0` (exit speed, m/s), `--d0` (diameter, m), `--end` (solver end value), and `--wint` (write interval in steps). Steady defaults are `27.3`, `0.04`, `1`, and `10`; transient defaults are `15.0`, `0.05`, `0.6`, and `10`.

For transient runs, use `transient_state/run.sh` from that case directory and apply parameter changes with `--mesh` before `--sim`. The transient case has no export stage.

To simulate the full nozzle case, starting in `cfd/`:

```bash
cd nozzle_steady_state
bash run.sh --all --Uin 27.3 --din 0.04 --dout 0.0317 --length 0.40
bash run.sh --pressure  # Repeats pressure analysis on existing results.
```

Nozzle dimensions are in metres and inlet speed is in m/s. Additional options include `--downstream`, `--farfield`, `--end`, `--wint`, and `--rho`. Pressure results are saved to `results/pressure_drop.csv` and `results/pressure_drop.png`.

All cases support `--mesh`, `--sim`, `--view`, `--clean`, and `--all`. **`--sim` and `--all` delete previous solution time directories except `0/`.** Parameter-setting commands edit case files in place. `--clean` removes simulation outputs while retaining `results/`.

## Analyze results

From `steady_state/`, export an existing simulation and fit the CFD velocity profiles through `run.sh`:

```bash
bash run.sh --export --prefix example
```

Check `TIME_DIR`, `U0`, and `D0` in `scripts/export.py` against your simulation before export or `--all`. Outputs go to `results/cfd/<prefix>/`: per-cell fields (`cfd_results.csv`), fit summaries, and plots. Omit `--prefix` to write directly to `results/cfd/`.

To fit your own anemometer measurements, place CSVs in `steady_state/data/`. Centerline files use `x,U1,U2,...`; radial files use `x,r,U1,U2,...`, where each `U` column is a repeated measurement. Positions are in metres and speeds in m/s.

From `steady_state/`, run:

```bash
python3 scripts/fit_measurements.py \
    --centerline data/centerline.csv \
    --radial data/radial.csv \
    --d0 0.04 --prefix example
```

Replace the filenames and `--d0` with your data and nozzle diameter. Omit `--radial` for centerline-only fitting. `U0` is fitted unless supplied with `--U0`. Fit summaries and diagnostic plots are saved to `results/measurements/<prefix>/`. Measurement data are not included.
