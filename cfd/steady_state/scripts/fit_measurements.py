# fit_measurements.py
# Fits jet velocity models to experimental blower/EDF measurements.

import argparse
import os

import matplotlib.pyplot as plt
import numpy as np

from analysis import (
    compute_metrics,
    exp_model,
    inv_model,
    radial_model,
    fit_model,
    fit_radial_profile,
    fit_sigma_r,
    read_measurements,
    sort_by_columns,
    write_centerline_summary,
    write_radial_summary,
    write_radial_spreading_summary,
)

# default configuration
D0 = 0.04
XC = 4.0

U0_GUESS = 30.0
K_GUESS = 1.0
B_GUESS = 6.0
X0_GUESS = -0.1
SIGMA_GUESS = np.radians(7.0)

RESULTS_DIR = "results/measurements"


def output_path(results_dir, filename, prefix=None):
    if not prefix:
        target_dir = results_dir
    else:
        clean_prefix = prefix.strip().strip("/\\")
        target_dir = (
            results_dir if not clean_prefix else os.path.join(results_dir, clean_prefix)
        )
    os.makedirs(target_dir, exist_ok=True)
    return os.path.join(target_dir, filename)


def fit_exp_centerline(x, U, d0, xc, fixed_u0=None):
    xc_abs = xc * d0
    mask = x > xc_abs
    x_fit = x[mask]
    U_fit = U[mask]

    if len(x_fit) < 2:
        raise ValueError(
            "Exponential centerline fit needs at least two points with x > XC * D0."
        )

    if fixed_u0 is not None:

        def model(x_values, k):
            return exp_model(x_values, fixed_u0, k, xc_abs)

        popt_fit, fit_errors = fit_model(
            model, x_fit, U_fit, p0=[K_GUESS], bounds=([0.0], [np.inf]), maxfev=20000
        )
        popt = np.array([fixed_u0, popt_fit[0]])
        perr = np.array([None, fit_errors[0]], dtype=object)
        U_pred = model(x_fit, *popt_fit)
        return x_fit, U_fit, U_pred, popt, perr

    def model(x_values, U0, k):
        return exp_model(x_values, U0, k, xc_abs)

    p0 = [max(U.max(), U0_GUESS), K_GUESS]
    bounds = ([0.0, 0.0], [np.inf, np.inf])
    popt, errors = fit_model(model, x_fit, U_fit, p0=p0, bounds=bounds, maxfev=20000)
    U_pred = model(x_fit, *popt)
    return x_fit, U_fit, U_pred, popt, errors


def fit_inv_centerline(x, U, d0, fixed_u0=None):
    x0_upper = min(x) - 1e-6

    if fixed_u0 is not None:

        def model(x_values, B, x0):
            return inv_model(x_values, fixed_u0, B, x0, d0)

        p0 = [B_GUESS, min(X0_GUESS, x0_upper - 1e-6)]
        bounds = ([0.0, -np.inf], [np.inf, x0_upper])
        # bounds = ([1e-9, -np.inf], [np.inf, -1e-9])

        # mask = (x >= 10 * D0) & (x <= 25 * D0)
        # x = x[mask]
        # U = U[mask]
        popt_fit, fit_errors = fit_model(model, x, U, p0=p0, bounds=bounds, maxfev=20000)
        popt = np.array([fixed_u0, popt_fit[0], popt_fit[1]])
        perr = np.array([None, fit_errors[0], fit_errors[1]], dtype=object)
        U_pred = model(x, *popt_fit)
        return x, U, U_pred, popt, perr

    def model(x_values, U0, B, x0):
        return inv_model(x_values, U0, B, x0, d0)

    p0 = [max(U.max(), U0_GUESS), B_GUESS, min(X0_GUESS, x0_upper - 1e-6)]
    bounds = ([0.0, 0.0, -np.inf], [np.inf, np.inf, x0_upper])
    mask = (x >= 4 * d0) & (x <= 25 * d0)
    x_mask = x[mask]
    U_mask = U[mask]
    popt, errors = fit_model(model, x_mask, U_mask, p0=p0, bounds=bounds, maxfev=20000)
    U_pred = model(x, *popt)
    return x, U, U_pred, popt, errors


def fit_radial_profiles(x, r, U_mean, U_min, U_mid, U_max, inv_popt, d0):
    results = []
    for x_station in np.unique(x):
        mask = x == x_station
        r_s = r[mask]
        U_s = U_mean[mask]
        U_min_s = U_min[mask]
        U_mid_s = U_mid[mask]
        U_max_s = U_max[mask]
        sort_idx = np.argsort(r_s)
        r_s = r_s[sort_idx]
        U_s = U_s[sort_idx]
        U_min_s = U_min_s[sort_idx]
        U_mid_s = U_mid_s[sort_idx]
        U_max_s = U_max_s[sort_idx]

        U_center = inv_model(
            np.array([x_station]), inv_popt[0], inv_popt[1], inv_popt[2], d0
        )[0]

        sigma_r, sigma_r_std, U_pred, metrics = fit_radial_profile(
            r_s, U_s, U_center, SIGMA_GUESS
        )
        results.append(
            {
                "x": x_station,
                "r": r_s,
                "U_mean": U_s,
                "U_min": U_min_s,
                "U_mid": U_mid_s,
                "U_max": U_max_s,
                "U_pred": U_pred,
                "U_center": U_center,
                "sigma_r": sigma_r,
                "sigma_r_std": sigma_r_std,
                "metrics": metrics,
            }
        )

    return results


def fit_sigma_spreading(radial_results):
    return fit_sigma_r(
        [result["x"] for result in radial_results],
        [result["sigma_r"] for result in radial_results],
    )


def plot_centerline_mean(
    data, exp_result, inv_result, d0, xc, results_dir, prefix=None
):
    x = data["x"]
    U_mean = data["U_mean"]
    x_plot = np.linspace(min(x), max(x), 500)
    xc_abs = xc * d0

    _, _, _, exp_popt, _ = exp_result
    _, _, _, inv_popt, _ = inv_result

    U_exp_plot = np.where(
        x_plot <= xc_abs,
        exp_popt[0],
        exp_model(x_plot, exp_popt[0], exp_popt[1], xc_abs),
    )
    U_inv_plot = inv_model(x_plot, inv_popt[0], inv_popt[1], inv_popt[2], d0)

    plt.figure(figsize=(10, 6))
    plt.plot(x, U_mean, "o", color="steelblue", label="Mean measured centerline")
    plt.plot(
        x_plot,
        U_exp_plot,
        "r-",
        label=f"Exponential U0={exp_popt[0]:.2f}, k={exp_popt[1]:.3f}",
    )
    plt.plot(
        x_plot, U_inv_plot, "g-", label=f"1/x U0={inv_popt[0]:.2f}, B={inv_popt[1]:.3f}"
    )
    plt.axvline(
        xc_abs, color="gray", linestyle="--", linewidth=1, label=f"x_c = {xc_abs:.3f} m"
    )
    plt.xlabel("x (m)")
    plt.ylabel("U (m/s)")
    plt.title("Mean Centerline Velocity Fit")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.savefig(output_path(results_dir, "centerline_mean_fit.png", prefix), dpi=150)
    plt.close()


def plot_centerline_repeatability(data, results_dir, prefix=None):
    x = data["x"]
    plt.figure(figsize=(10, 6))
    plt.fill_between(
        x,
        data["U_min"],
        data["U_max"],
        color="steelblue",
        alpha=0.2,
        label="Min-max range",
    )
    plt.plot(
        x, data["U_min"], color="steelblue", linestyle="--", linewidth=1.5, label="Min"
    )
    plt.plot(x, data["U_mid"], color="black", linewidth=2, label="Median")
    plt.plot(
        x, data["U_max"], color="steelblue", linestyle="--", linewidth=1.5, label="Max"
    )
    plt.xlabel("x (m)")
    plt.ylabel("U (m/s)")
    plt.title("Centerline Repeatability Range")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.savefig(
        output_path(results_dir, "centerline_repeatability_range.png", prefix), dpi=150
    )
    plt.close()


def plot_radial_mean(radial_results, results_dir, prefix=None):
    plt.figure(figsize=(10, 6))
    for result in radial_results:
        r = result["r"]
        r_plot = np.linspace(min(r), max(r), 300)
        U_plot = radial_model(r_plot, result["U_center"], result["sigma_r"])
        plt.plot(
            r, result["U_mean"], "o", markersize=4, label=f"x={result['x']:.3g} m mean"
        )
        plt.plot(r_plot, U_plot, "-", linewidth=1.5, label=f"x={result['x']:.3g} m fit")

    plt.xlabel("r (m)")
    plt.ylabel("U (m/s)")
    plt.title("Mean Radial Gaussian Fits")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.savefig(output_path(results_dir, "radial_mean_fits.png", prefix), dpi=150)
    plt.close()


def plot_radial_repeatability(radial_results, results_dir, prefix=None):
    plt.figure(figsize=(10, 6))
    for result in radial_results:
        label_prefix = f"x={result['x']:.3g} m"
        plt.fill_between(result["r"], result["U_min"], result["U_max"], alpha=0.15)
        plt.plot(
            result["r"],
            result["U_min"],
            linestyle="--",
            linewidth=1,
            label=f"{label_prefix} min",
        )
        plt.plot(
            result["r"], result["U_mid"], linewidth=2, label=f"{label_prefix} median"
        )
        plt.plot(
            result["r"],
            result["U_max"],
            linestyle="--",
            linewidth=1,
            label=f"{label_prefix} max",
        )

    plt.xlabel("r (m)")
    plt.ylabel("U (m/s)")
    plt.title("Radial Repeatability Range")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.savefig(
        output_path(results_dir, "radial_repeatability_range.png", prefix), dpi=150
    )
    plt.close()


def plot_radial_spreading(
    radial_results, coeffs, theta_spread, results_dir, prefix=None
):
    x_stations = np.array([result["x"] for result in radial_results], dtype=float)
    sigma_r_values = np.array(
        [result["sigma_r"] for result in radial_results], dtype=float
    )

    plt.figure(figsize=(8, 5))
    plt.plot(
        x_stations,
        sigma_r_values * 1000,
        "o",
        color="steelblue",
        markersize=8,
        label="Fitted sigma_r",
    )

    if len(x_stations) >= 2:
        x_line = np.linspace(x_stations.min(), x_stations.max(), 100)
        sigma_line = np.polyval(coeffs, x_line) * 1000
        plt.plot(
            x_line,
            sigma_line,
            "r-",
            linewidth=2,
            label=f"Linear fit (theta = {theta_spread:.2f} deg)",
        )

    plt.xlabel("x (m)")
    plt.ylabel("sigma_r (mm)")
    plt.title("Measured Radial Spreading of the Jet")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.savefig(output_path(results_dir, "radial_spreading.png", prefix), dpi=150)
    plt.close()


def print_centerline_result(name, param_names, popt, perr, metrics):
    print(f"\n{name} centerline fit:")
    for param_name, value, std in zip(param_names, popt, perr):
        if std is None:
            print(f"  {param_name:<4}= {value:.6g} (fixed)")
        else:
            print(f"  {param_name:<4}= {value:.6g} +/- {std:.6g}")
    print(f"  RMSE = {metrics['rmse']:.4g} m/s")
    print(f"  MAE  = {metrics['mae']:.4g} m/s")
    print(f"  R2   = {metrics['r2']:.6g}")
    print(f"  Mean |rel error| = {metrics['mean_abs_rel_err']:.3g} %")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Fit jet velocity models to experimental CSV data with repeated speed measurements. "
            "Centerline CSV: x,U1,U2,U3. Radial CSV: x,r,U1,U2,U3."
        )
    )
    parser.add_argument(
        "--centerline",
        help="CSV file with columns x plus speed columns, e.g. U1,U2,U3.",
    )
    parser.add_argument(
        "--radial", help="CSV file with columns x,r plus speed columns, e.g. U1,U2,U3."
    )
    parser.add_argument(
        "--d0", type=float, default=D0, help=f"Nozzle diameter in m. Default: {D0}"
    )
    parser.add_argument(
        "--xc",
        type=float,
        default=XC,
        help=f"Potential core length in D0. Default: {XC}",
    )
    parser.add_argument(
        "--U0", type=float, help="Use a fixed centerline U0 instead of fitting U0."
    )
    parser.add_argument(
        "--prefix", help="Optional subdirectory name for saved plots and CSV files."
    )
    parser.add_argument(
        "--results",
        default=RESULTS_DIR,
        help=f"Output directory. Default: {RESULTS_DIR}",
    )
    args = parser.parse_args()

    if not args.centerline and not args.radial:
        parser.error("Provide at least one input: --centerline and/or --radial.")
    if args.radial and not args.centerline:
        parser.error(
            "--radial requires --centerline so the inverse model can provide U_center(x)."
        )

    os.makedirs(args.results, exist_ok=True)
    inv_popt = None

    if args.centerline:
        centerline_data = sort_by_columns(
            read_measurements(args.centerline, ["x"]), ["x"]
        )
        x = centerline_data["x"]
        U_mean = centerline_data["U_mean"]

        print(
            f"\nCenterline speed columns: {', '.join(centerline_data['speed_columns'])}"
        )
        if args.U0 is None:
            print("Centerline U0 mode: fitted")
        else:
            print(f"Centerline U0 mode: fixed at {args.U0:.6g} m/s")

        exp_result = fit_exp_centerline(x, U_mean, args.d0, args.xc, fixed_u0=args.U0)
        inv_result = fit_inv_centerline(x, U_mean, args.d0, fixed_u0=args.U0)

        x_exp, U_exp, U_exp_pred, exp_popt, exp_perr = exp_result
        x_inv, U_inv, U_inv_pred, inv_popt, inv_perr = inv_result
        exp_metrics = compute_metrics(U_exp, U_exp_pred)
        inv_metrics = compute_metrics(U_inv, U_inv_pred)

        print_centerline_result(
            "Exponential", ["U0", "k"], exp_popt, exp_perr, exp_metrics
        )
        print_centerline_result(
            "1/x", ["U0", "B", "x0"], inv_popt, inv_perr, inv_metrics
        )

        write_centerline_summary(
            output_path(args.results, "centerline_fit_summary.csv", args.prefix),
            [
                (
                    "Exponential",
                    [("U0", exp_popt[0], exp_perr[0]), ("k", exp_popt[1], exp_perr[1])],
                    [
                        ("RMSE (m/s)", exp_metrics["rmse"]),
                        ("MAE (m/s)", exp_metrics["mae"]),
                        ("R2", exp_metrics["r2"]),
                        ("Max abs error (m/s)", exp_metrics["max_err"]),
                        ("Mean |rel error| (%)", exp_metrics["mean_abs_rel_err"]),
                    ],
                ),
                (
                    "1/x",
                    [
                        ("U0", inv_popt[0], inv_perr[0]),
                        ("B", inv_popt[1], inv_perr[1]),
                        ("x0", inv_popt[2], inv_perr[2]),
                    ],
                    [
                        ("RMSE (m/s)", inv_metrics["rmse"]),
                        ("MAE (m/s)", inv_metrics["mae"]),
                        ("R2", inv_metrics["r2"]),
                        ("Max abs error (m/s)", inv_metrics["max_err"]),
                        ("Mean |rel error| (%)", inv_metrics["mean_abs_rel_err"]),
                    ],
                ),
            ],
        )
        plot_centerline_mean(
            centerline_data,
            exp_result,
            inv_result,
            args.d0,
            args.xc,
            args.results,
            args.prefix,
        )
        plot_centerline_repeatability(centerline_data, args.results, args.prefix)

    if args.radial:
        radial_data = sort_by_columns(
            read_measurements(args.radial, ["x", "r"]), ["x", "r"]
        )
        print(f"\nRadial speed columns: {', '.join(radial_data['speed_columns'])}")
        radial_results = fit_radial_profiles(
            radial_data["x"],
            radial_data["r"],
            radial_data["U_mean"],
            radial_data["U_min"],
            radial_data["U_mid"],
            radial_data["U_max"],
            inv_popt,
            args.d0,
        )

        print(
            "\nGaussian radial fits with U_center fixed from inverse centerline model:"
        )
        for result in radial_results:
            print(
                f"  x={result['x']:.6g} m | "
                f"U_center={result['U_center']:.6g} m/s | "
                f"sigma_r={result['sigma_r']:.6g} +/- {result['sigma_r_std']:.6g} m | "
                f"RMSE={result['metrics']['rmse']:.4g} m/s"
            )

        coeffs, spreading_rate, theta_spread = fit_sigma_spreading(radial_results)
        print(f"\nLinear spreading rate d(sigma_r)/dx = {spreading_rate:.4f} m/m")
        print(f"Equivalent half-angle = {theta_spread:.2f} deg")

        write_radial_summary(
            output_path(args.results, "radial_fit_summary.csv", args.prefix),
            radial_results,
        )
        write_radial_spreading_summary(
            output_path(args.results, "radial_spreading_summary.csv", args.prefix),
            coeffs,
            spreading_rate,
            theta_spread,
        )
        plot_radial_mean(radial_results, args.results, args.prefix)
        plot_radial_spreading(
            radial_results, coeffs, theta_spread, args.results, args.prefix
        )
        plot_radial_repeatability(radial_results, args.results, args.prefix)

    print(f"\nSaved measurement fit outputs to {args.results}")


if __name__ == "__main__":
    main()
