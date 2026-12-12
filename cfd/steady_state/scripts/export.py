# export.py
# Exports CFD data

import argparse
import csv
import os

import numpy as np
import matplotlib.pyplot as plt

from analysis import (
    load_cfd_fields,
    extract_centerline,
    extract_radial,
    exp_model,
    inv_model,
    radial_model,
    fit_model,
    fit_sigma_r,
    compute_metrics,
    compute_force,
    fit_radial_profile,
    write_centerline_summary,
    write_radial_spreading_summary,
    write_radial_summary,
)

# Configuration
TIME_DIR = "0.5"

U0 = 30.5
D0 = 0.0317
XC = 4.0
R_TOL = 0.005
X_TOL = 0.02

K_GUESS = 1.0
B_GUESS = 6.0
X0_GUESS = -0.1
SIGMA_GUESS = np.radians(7.0)

X_STATIONS = np.array([5, 10, 15, 20]) * D0

RHO = 1.225
CD = 1.0
A_REF = 0.01


def main():
    """Export the configured CFD solution, fitted profiles, and diagnostic plots."""
    from fluidfoam import readscalar

    CASE_DIR = os.getcwd()
    parser = argparse.ArgumentParser(description="Export CFD fields, model metrics, and plots.")
    parser.add_argument("--prefix", help="Optional single subdirectory name within results/cfd.")
    args = parser.parse_args()
    if args.prefix is not None:
        prefix = args.prefix.strip()
        if not prefix or prefix in (".", "..") or "/" in prefix or "\\" in prefix:
            parser.error("--prefix must be a single directory name")
    else:
        prefix = None

    RESULTS_DIR = os.path.join("results", "cfd", prefix) if prefix else os.path.join("results", "cfd")
    os.makedirs(RESULTS_DIR, exist_ok=True)

    def output_path(filename):
        return os.path.join(RESULTS_DIR, filename)

    def save_plot(figure, filename, description):
        path = output_path(filename)
        figure.savefig(path, dpi=150)
        print(f"{description} saved to {path}")

    data = load_cfd_fields(CASE_DIR, TIME_DIR)
    x, r, Ux = data["x"], data["r"], data["Ux"]
    core_end = XC * D0

    # Print mesh info and cell counts
    total_cells = len(x)
    print(f"Total number of cells: {total_cells}")
    print(f"x range: {x.min():.3f} to {x.max():.3f} m")
    print(f"r range: {r.min():.3f} to {r.max():.3f} m")

    # Export one row per CFD cell at the selected OpenFOAM time.
    scalar_fields = [readscalar(CASE_DIR, TIME_DIR, name) for name in ("p", "k", "epsilon", "nut")]
    fields = (x, data["y"], data["z"], r,
              Ux, data["Uy"], data["Uz"],
              np.sqrt(Ux**2 + data["Uy"]**2 + data["Uz"]**2),
              *scalar_fields)
    if any(len(field) != total_cells for field in fields):
        raise ValueError("CFD field lengths do not match the mesh cell count")

    cfd_filename = output_path("cfd_results.csv")
    with open(cfd_filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time", "x", "y", "z", "r", "Ux", "Uy", "Uz",
                         "U_magnitude", "p", "k", "epsilon", "nut"])
        writer.writerows((TIME_DIR, *values) for values in zip(*fields))
    print(f"CFD cell data saved to {cfd_filename}")

    # Extract centerline and decay zone data
    x_cl, U_cl = extract_centerline(x, r, Ux, R_TOL)
    decay_mask = x_cl > core_end
    x_decay, U_decay = x_cl[decay_mask], U_cl[decay_mask]
    print(f"\ncenterline cells found: {len(x_cl)}")
    print(f"Decay zone cells (x > {XC*D0:.2f} m): {len(x_decay)}")

    # mask = (x_cl >= 6 * D0) & (x_cl <= 25 * D0)
    # x_mask = x_cl[mask]
    # U_mask = U_cl[mask]

    # Fit decay models to the centerline decay data
    def exponential(x_values, k):
        return exp_model(x_values, U0, k, core_end)

    def inverse(x_values, B, x0):
        return inv_model(x_values, U0, B, x0, D0)

    exp_params, exp_errors = fit_model(exponential, x_decay, U_decay, p0=[K_GUESS])
    inv_params, inv_errors = fit_model(inverse, x_decay, U_decay, p0=[B_GUESS, X0_GUESS])
    k_fitted, k_std = exp_params[0], exp_errors[0]
    B_fitted, x0_fitted = inv_params
    B_std, x0_std = inv_errors
    print(f"\nExponential model fit:")
    print(f"  k = {k_fitted:.4f} +/- {k_std:.4f} m^-1")
    print(f"\n1/x model fit:")
    print(f"  B  = {B_fitted:.4f} +/- {B_std:.4f}")
    print(f"  x0 = {x0_fitted:.4f} +/- {x0_std:.4f} m")

    # Extract radial profiles at specified x stations
    radial_results = []
    sigma_r_values = []

    print(f"\nRadial model fit:")
    for x_s in X_STATIONS:
        r_s, U_s = extract_radial(x, r, Ux, x_s, X_TOL)
        U_center = inverse(np.array([x_s]), B_fitted, x0_fitted)[0]

        sigma_r_fit, sigma_r_std, _, radial_metrics = fit_radial_profile(
            r_s, U_s, U_center, SIGMA_GUESS
        )
        theta_fit = np.degrees(np.arctan(sigma_r_fit / x_s))
        radial_results.append(
            {
                "x": x_s,
                "U_center": U_center,
                "sigma_r": sigma_r_fit,
                "sigma_r_std": sigma_r_std,
                "metrics": radial_metrics,
            }
        )
        sigma_r_values.append(sigma_r_fit)

        print(
            f"x = {x_s:.1f} m \tU_center = {U_center:.2f} m/s "
            f"\tsigma_r = {sigma_r_fit*1000:.1f} +/- {sigma_r_std*1000:.1f} mm "
            f"\ttheta = {theta_fit:.2f} deg \tRMSE = {radial_metrics['rmse']:.4g} m/s "
            f"\tcells used: {len(r_s)}"
        )

    # Fit sigma_r linear model
    coeffs, spreading_rate, theta_spread = fit_sigma_r(X_STATIONS, sigma_r_values)
    print(f"\nLinear spreading rate d(sigma_r)/dx = {spreading_rate:.4f} m/m")
    print(f"Equivalent half-angle = {theta_spread:.2f} deg")

    # Compute metrics
    U_exp_pred = exponential(x_decay, k_fitted)
    U_inv_pred = inverse(x_decay, B_fitted, x0_fitted)
    metrics_exp = compute_metrics(U_decay, U_exp_pred)
    metrics_inv = compute_metrics(U_decay, U_inv_pred)
    print(f"\nExponential model metrics:")
    print(f"  RMSE            : {metrics_exp['rmse']:.4f} m/s")
    print(f"  MAE             : {metrics_exp['mae']:.4f} m/s")
    print(f"  R²              : {metrics_exp['r2']:.6f}")
    print(f"  Max abs error   : {metrics_exp['max_err']:.4f} m/s")
    print(f"  Mean rel error  : {np.mean(np.abs(metrics_exp['rel_err'])):.2f} %")
    print(f"\nInverse model metrics:")
    print(f"  RMSE            : {metrics_inv['rmse']:.4f} m/s")
    print(f"  MAE             : {metrics_inv['mae']:.4f} m/s")
    print(f"  R²              : {metrics_inv['r2']:.6f}")
    print(f"  Max abs error   : {metrics_inv['max_err']:.4f} m/s")
    print(f"  Mean rel error  : {np.mean(np.abs(metrics_inv['rel_err'])):.2f} %")

    # Compute force error
    F_true = compute_force(U_decay, RHO, CD, A_REF)
    F_exp = compute_force(U_exp_pred, RHO, CD, A_REF)
    F_inv = compute_force(U_inv_pred, RHO, CD, A_REF)
    F_rel_err_exp = (F_exp - F_true) / F_true * 100
    F_rel_err_inv = (F_inv - F_true) / F_true * 100
    print(f"\nDrag force error")
    print(f"  Exponential: mean|rel force error| : {np.mean(np.abs(F_rel_err_exp)):.2f} %")
    print(f"  1/x model: mean|rel force error| : {np.mean(np.abs(F_rel_err_inv)):.2f} %")

    # Export fit parameters and metrics using the same layouts as fit_measurements.py.
    centerline_summary_filename = output_path("centerline_fit_summary.csv")
    write_centerline_summary(
        centerline_summary_filename,
        [
            (
                "Exponential",
                [("U0", U0, None), ("k", k_fitted, k_std)],
                [
                    ("RMSE (m/s)", metrics_exp["rmse"]),
                    ("MAE (m/s)", metrics_exp["mae"]),
                    ("R2", metrics_exp["r2"]),
                    ("Max abs error (m/s)", metrics_exp["max_err"]),
                    ("Mean |rel error| (%)", metrics_exp["mean_abs_rel_err"]),
                    ("Mean |force error| (%)", np.mean(np.abs(F_rel_err_exp))),
                ],
            ),
            (
                "1/x",
                [("U0", U0, None), ("B", B_fitted, B_std), ("x0", x0_fitted, x0_std)],
                [
                    ("RMSE (m/s)", metrics_inv["rmse"]),
                    ("MAE (m/s)", metrics_inv["mae"]),
                    ("R2", metrics_inv["r2"]),
                    ("Max abs error (m/s)", metrics_inv["max_err"]),
                    ("Mean |rel error| (%)", metrics_inv["mean_abs_rel_err"]),
                    ("Mean |force error| (%)", np.mean(np.abs(F_rel_err_inv))),
                ],
            ),
        ],
    )

    radial_summary_filename = output_path("radial_fit_summary.csv")
    write_radial_summary(radial_summary_filename, radial_results)

    radial_spreading_summary_filename = output_path("radial_spreading_summary.csv")
    write_radial_spreading_summary(
        radial_spreading_summary_filename,
        coeffs,
        spreading_rate,
        theta_spread,
    )
    print(
        "\nFit summaries saved to "
        f"{centerline_summary_filename}, {radial_summary_filename}, "
        f"and {radial_spreading_summary_filename}"
    )

    # Plots #
    x_plot = np.linspace(0, 50 * D0, 500)
    U_exp_full = np.where(x_plot <= XC*D0, U0, exponential(x_plot, k_fitted))
    U_inv_full = np.where(x_plot <= XC*D0, U0, inverse(x_plot, B_fitted, x0_fitted))

    # PLOT 1: Model comparison plot
    fig_model = plt.figure(figsize=(10, 6))
    # ax = plt.gca()
    plt.plot(x_cl, U_cl, 'o', markersize=2, color='steelblue', alpha=0.6, label='CFD centerline')
    plt.plot(x_plot, U_exp_full, 'r-', linewidth=2, label=f'Exponential (k = {k_fitted:.3f} m^-1)')
    plt.plot(x_plot, U_inv_full, 'g-', linewidth=2, label=f'1/x model (B = {B_fitted:.3f}, x0 = {x0_fitted:.3f} m)')
    plt.axvline(XC*D0, color='gray', linestyle='--', linewidth=1, label=f'x_c = {XC*D0:.2f} m')
    plt.xlabel('x (m)')
    plt.ylabel('U (m/s)')
    plt.title('Centerline Velocity Model Comparison')
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.xlim(0, 50*D0)
    plt.ylim(0, U0*1.1)
    save_plot(fig_model, "centerline_model_comparison.png", "Model comparison plot")

    # PLOT 2: Residual plot
    fig_res = plt.figure(figsize=(10, 4))
    plt.plot(x_decay, metrics_exp['residuals'], 'r-', linewidth=1.5, label=f'Exponential residuals (RMSE = {metrics_exp['rmse']:.3f} m/s)')
    plt.plot(x_decay, metrics_inv['residuals'], 'g-', linewidth=1.5, label=f'1/x residuals (RMSE = {metrics_inv['rmse']:.3f} m/s)')
    plt.axhline(0, color='black', linewidth=0.8, linestyle='--')
    plt.xlabel('x (m)')
    plt.ylabel('U Residual (m/s)')
    plt.title('Model Residuals over Decay Zone')
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.xlim(XC*D0, 50*D0)
    save_plot(fig_res, "centerline_model_residuals.png", "Model residuals plot")

    # PLOT 3: Radial spreading plot
    fig_rad = plt.figure(figsize=(8, 5))
    x_stations_arr = np.array(X_STATIONS)
    sigma_r_arr = np.array(sigma_r_values)
    plt.plot(x_stations_arr, sigma_r_arr * 1000, 'o', color='steelblue', markersize=8, label='Fitted sigma_r')
    x_line = np.linspace(x_stations_arr.min(), x_stations_arr.max(), 100)
    sigma_line = np.polyval(coeffs, x_line) * 1000
    plt.plot(x_line, sigma_line, 'r-', linewidth=2, label=f'Linear fit (θ = {theta_spread:.2f}°)')
    plt.xlabel('x (m)')
    plt.ylabel('sigma_r (mm)')
    plt.title('Radial Spreading of the Jet')
    plt.legend()
    plt.grid(True, alpha=0.3)
    save_plot(fig_rad, "radial_spreading.png", "Radial spreading plot")

    # PLOT 4: Force relative error plot
    fig_force = plt.figure(figsize=(8, 5))
    plt.plot(x_decay, F_rel_err_exp, 'r-', linewidth=2, label='Exponential')
    plt.plot(x_decay, F_rel_err_inv, 'g-', linewidth=2, label='1/x model')
    plt.axhline(0, color='black', linewidth=0.8, linestyle='--')
    plt.xlabel('x (m)')
    plt.ylabel('Relative force error (%)')
    plt.title('Force error (F ∝ U^2)')
    plt.legend()
    plt.grid(True, alpha=0.3)
    save_plot(fig_force, "force_error.png", "Force error plot")

    # plt.show()


if __name__ == "__main__":
    main()
