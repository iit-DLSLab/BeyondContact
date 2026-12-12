# analysis.py
# Shared models, fitting, CSV I/O, and OpenFOAM field analysis for BeyondContact.

import csv
import os
from pathlib import Path

import numpy as np
from scipy.optimize import curve_fit

try:
    from fluidfoam import readmesh, readvector
except ImportError:
    readmesh = None
    readvector = None


# Velocity models and error metrics

def exp_model(x, U0, k, XC):
    """Exponential decay; XC is the potential-core length in metres."""
    return U0 * np.exp(-k * (x - XC))


def inv_model(x, U0, B, x0, D0):
    """Inverse-distance decay with velocity U0 inside the potential core."""
    # return np.minimum(U0, B * U0 * D0 / (x - x0))
    x = np.asarray(x, dtype=float)
    x_c = x0 + B * D0

    U = np.full_like(x, U0)
    mask = x > x_c
    U[mask] = B * U0 * D0 / (x[mask] - x0)
    return U


def radial_model(r, A, sigma_r):
    return A * np.exp(-r**2 / (2 * sigma_r**2))


def compute_metrics(U_true, U_pred):
    residuals = U_true - U_pred
    rmse = np.sqrt(np.mean(residuals**2))
    mae = np.mean(np.abs(residuals))
    ss_res = np.sum(residuals**2)
    ss_tot = np.sum((U_true - np.mean(U_true))**2)
    r2 = np.nan if ss_tot == 0 else 1 - ss_res / ss_tot
    max_err = np.max(np.abs(residuals))
    rel_err = np.divide(
        residuals,
        U_true,
        out=np.full_like(residuals, np.nan, dtype=float),
        where=U_true != 0,
    ) * 100
    return dict(
        rmse=rmse,
        mae=mae,
        r2=r2,
        max_err=max_err,
        mean_abs_rel_err=np.nanmean(np.abs(rel_err)),
        rel_err=rel_err,
        residuals=residuals,
    )


# Shared fitting

def fit_model(model, x, velocity, *, p0, **options):
    """Fit a model and return parameters and their covariance-based standard errors.

    Callers bind known parameters in a callable. Bounds and other curve_fit
    options remain explicit at the call site.
    """
    parameters, covariance = curve_fit(model, x, velocity, p0=p0, **options)
    return parameters, np.sqrt(np.diag(covariance))


def fit_radial_profile(r, velocity, center_velocity, sigma_guess):
    """Fit Gaussian width with fixed center velocity; return width, std, predictions, metrics."""
    def model(radius, sigma_r):
        return radial_model(radius, center_velocity, sigma_r)

    parameters, errors = fit_model(
        model, r, velocity, p0=[sigma_guess],
        bounds=([1e-9], [np.inf]), maxfev=20000,
    )
    predicted = model(r, *parameters)
    return parameters[0], errors[0], predicted, compute_metrics(velocity, predicted)


def fit_sigma_r(x_stations, sigma_r_values):
    """Fit sigma_r = slope*x + intercept and return coefficients, slope, and angle."""
    x_stations = np.asarray(x_stations, dtype=float)
    sigma_r_values = np.asarray(sigma_r_values, dtype=float)
    valid = ~np.isnan(sigma_r_values)
    if valid.sum() < 2:
        return np.array([0.0, 0.0]), 0.0, 0.0
    coeffs = np.polyfit(x_stations[valid], sigma_r_values[valid], 1)
    spreading_rate = coeffs[0]
    return coeffs, spreading_rate, np.degrees(np.arctan(spreading_rate))


# Measurement and result I/O

def read_measurements(filename, coordinate_columns):
    """Read repeated velocity samples, preserving input order and computing statistics."""
    with open(filename, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        raw_fieldnames = reader.fieldnames or []
        fieldnames = [fieldname.strip() for fieldname in raw_fieldnames]
        reader.fieldnames = fieldnames
        missing = [column for column in coordinate_columns if column not in fieldnames]
        if missing:
            raise ValueError(
                f"{filename} is missing coordinate column(s): {', '.join(missing)}. "
                f"Found: {', '.join(fieldnames)}"
            )

        speed_columns = [
            column for column in fieldnames if column not in coordinate_columns
        ]
        if not speed_columns:
            raise ValueError(
                f"{filename} must include at least one speed column after "
                f"{', '.join(coordinate_columns)}. Example: U1,U2,U3"
            )

        data = {column: [] for column in coordinate_columns}
        speeds = []
        for row in reader:
            row = {key.strip(): value for key, value in row.items()}
            for column in coordinate_columns:
                data[column].append(float(row[column]))
            speeds.append([float(row[column]) for column in speed_columns])

    if not speeds:
        raise ValueError(f"{filename} has no measurements")

    speed_values = np.array(speeds, dtype=float)
    for column in coordinate_columns:
        data[column] = np.array(data[column], dtype=float)

    data["U_mean"] = np.mean(speed_values, axis=1)
    data["U_min"] = np.min(speed_values, axis=1)
    data["U_max"] = np.max(speed_values, axis=1)
    data["U_mid"] = np.median(speed_values, axis=1)
    data["U_std"] = (
        speed_values.std(axis=1, ddof=1)
        if speed_values.shape[1] > 1 else np.zeros(len(speeds))
    )
    data["speed_columns"] = speed_columns
    return data


def sort_by_columns(data, columns):
    """Sort per-row arrays in place by coordinates; leave column metadata unchanged."""
    sort_values = tuple(data[column] for column in reversed(columns))
    sort_idx = np.lexsort(sort_values)
    for column, values in list(data.items()):
        if isinstance(values, np.ndarray) and len(values) == len(sort_idx):
            data[column] = values[sort_idx]
    return data


def write_centerline_summary(filename, rows):
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Model", "Type", "Name", "Value", "Std"])
        for model_name, params, metrics in rows:
            for name, value, std in params:
                std_value = "" if std is None else f"{std:.8g}"
                writer.writerow(
                    [model_name, "parameter", name, f"{value:.8g}", std_value]
                )
            for name, value in metrics:
                writer.writerow([model_name, "metric", name, f"{value:.8g}", ""])


def write_radial_summary(filename, radial_results):
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "x",
                "U_center_from_inverse",
                "sigma_r",
                "sigma_r_std",
                "RMSE",
                "MAE",
                "R2",
            ]
        )
        for result in radial_results:
            metrics = result["metrics"]
            writer.writerow(
                [
                    f"{result['x']:.8g}",
                    f"{result['U_center']:.8g}",
                    f"{result['sigma_r']:.8g}",
                    f"{result['sigma_r_std']:.8g}",
                    f"{metrics['rmse']:.8g}",
                    f"{metrics['mae']:.8g}",
                    f"{metrics['r2']:.8g}",
                ]
            )


def write_radial_spreading_summary(filename, coeffs, spreading_rate, theta_spread):
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Metric", "Value"])
        writer.writerow(["sigma_r_slope_m_per_m", f"{spreading_rate:.8g}"])
        writer.writerow(["sigma_r_intercept_m", f"{coeffs[1]:.8g}"])
        writer.writerow(["theta_spread_deg", f"{theta_spread:.8g}"])


def read_cfd(path):
    data = np.genfromtxt(path, delimiter=",", names=True)
    if data.size == 0 or not {"x", "r", "Ux"}.issubset(data.dtype.names or ()):
        raise ValueError(f"{path} must contain x, r, and Ux columns")
    return np.atleast_1d(data)


def read_centerline_fit(path):
    path = Path(path)
    fits = {}
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            fits.setdefault(row["Model"], {"parameter": {}, "metric": {}})
            fits[row["Model"]][row["Type"]][row["Name"]] = float(row["Value"])
    for model, parameters in (("Exponential", ("U0", "k")), ("1/x", ("U0", "B", "x0"))):
        if model not in fits or any(
            name not in fits[model]["parameter"] for name in parameters
        ):
            raise ValueError(f"{path} is missing {model} fit parameters")
        if "RMSE (m/s)" not in fits[model]["metric"]:
            raise ValueError(f"{path} is missing {model} RMSE")
    return fits


def read_radial_fit(path):
    path = Path(path)
    with path.open(newline="") as file:
        fits = [
            {name: float(value) for name, value in row.items()}
            for row in csv.DictReader(file)
        ]
    if not fits:
        raise ValueError(f"{path} has no radial fits")
    return fits


# OpenFOAM field access and profile extraction

def load_cfd_fields(case_dir, time_dir):
    """Read cell coordinates and velocity components into a dictionary of arrays."""
    if readmesh is None or readvector is None:
        raise ImportError("fluidfoam is required to read OpenFOAM CFD results.")
    x, y, z = readmesh(case_dir)
    Ux, Uy, Uz = readvector(case_dir, time_dir, "U")
    return dict(x=x, y=y, z=z, r=np.sqrt(y**2 + z**2), Ux=Ux, Uy=Uy, Uz=Uz)


def extract_centerline(x, r, velocity, r_tol):
    """Select cells within r_tol of the axis, preserving their original order."""
    mask = r < r_tol
    return x[mask], velocity[mask]


def extract_radial(x, r, velocity, station, x_tol):
    """Select cells within x_tol of an axial station and sort by radius."""
    mask = np.abs(x - station) < x_tol
    radius, speed = r[mask], velocity[mask]
    order = np.argsort(radius)
    return radius[order], speed[order]


def compute_force(velocity, rho, cd, area):
    """Compute drag force from speed, density, coefficient, and reference area."""
    return 0.5 * rho * velocity**2 * cd * area

