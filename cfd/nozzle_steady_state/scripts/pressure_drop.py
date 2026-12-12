#!/usr/bin/env python3
"""Extract and plot area-weighted pressure drop for a nozzle OpenFOAM case."""

import argparse
import csv
import math
import os
import re
from pathlib import Path


VECTOR_RE = re.compile(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)")


def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//.*", "", text)
    return text


def numeric_time_dirs(case_dir):
    times = []
    for path in case_dir.iterdir():
        if path.is_dir() and path.name != "0":
            try:
                times.append((float(path.name), path))
            except ValueError:
                pass
    return [path for _, path in sorted(times)]


def read_points(path):
    text = strip_comments(path.read_text())
    return [tuple(map(float, match.groups())) for match in VECTOR_RE.finditer(text)]


def read_faces(path):
    text = strip_comments(path.read_text())
    faces = []
    for match in re.finditer(r"(\d+)\(([^()]*)\)", text):
        n_points = int(match.group(1))
        labels = [int(value) for value in match.group(2).split()]
        if len(labels) == n_points:
            faces.append(labels)
    return faces


def read_label_list(path):
    text = strip_comments(path.read_text())
    body = re.search(r"\n\s*\d+\s*\(\s*(.*?)\s*\)\s*$", text, flags=re.S)
    if not body:
        raise ValueError(f"Could not parse label list: {path}")
    return [int(value) for value in body.group(1).split()]


def read_boundary(path):
    text = strip_comments(path.read_text())
    patches = {}
    for match in re.finditer(r"^\s*(\w+)\s*\{(.*?)^\s*\}", text, flags=re.S | re.M):
        name = match.group(1)
        body = match.group(2)
        n_faces = re.search(r"\bnFaces\s+(\d+)\s*;", body)
        start_face = re.search(r"\bstartFace\s+(\d+)\s*;", body)
        if n_faces and start_face:
            patches[name] = {
                "nFaces": int(n_faces.group(1)),
                "startFace": int(start_face.group(1)),
            }
    return patches


def read_internal_scalar_field(path):
    text = strip_comments(path.read_text())
    uniform = re.search(r"\binternalField\s+uniform\s+([-+0-9.eE]+)\s*;", text)
    if uniform:
        return float(uniform.group(1))

    nonuniform = re.search(
        r"\binternalField\s+nonuniform\s+List<scalar>\s+\d+\s*\(\s*(.*?)\s*\)\s*;",
        text,
        flags=re.S,
    )
    if not nonuniform:
        raise ValueError(f"Could not parse internal scalar field: {path}")
    return [float(value) for value in nonuniform.group(1).split()]


def read_patch_scalar_values(field_path, patch_name):
    text = strip_comments(field_path.read_text())
    patch_match = re.search(rf"^\s*{re.escape(patch_name)}\s*\{{(.*?)^\s*\}}", text, flags=re.S | re.M)
    if not patch_match:
        return None

    body = patch_match.group(1)
    uniform = re.search(r"\bvalue\s+uniform\s+([-+0-9.eE]+)\s*;", body)
    if uniform:
        return float(uniform.group(1))

    nonuniform = re.search(
        r"\bvalue\s+nonuniform\s+List<scalar>\s+\d+\s*\(\s*(.*?)\s*\)\s*;",
        body,
        flags=re.S,
    )
    if nonuniform:
        return [float(value) for value in nonuniform.group(1).split()]
    return None


def vector_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vector_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vector_mag(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def face_area(face, points):
    if len(face) < 3:
        return 0.0
    p0 = points[face[0]]
    area = 0.0
    for i in range(1, len(face) - 1):
        edge_a = vector_sub(points[face[i]], p0)
        edge_b = vector_sub(points[face[i + 1]], p0)
        area += 0.5 * vector_mag(vector_cross(edge_a, edge_b))
    return area


def patch_area_weighted_pressure(field_path, patch_name, patch, points, faces, owners, internal_values):
    start = patch["startFace"]
    n_faces = patch["nFaces"]
    patch_values = read_patch_scalar_values(field_path, patch_name)

    weighted_sum = 0.0
    area_sum = 0.0
    for local_i, face_i in enumerate(range(start, start + n_faces)):
        area = face_area(faces[face_i], points)
        if isinstance(patch_values, list):
            value = patch_values[local_i]
        elif isinstance(patch_values, float):
            value = patch_values
        elif isinstance(internal_values, list):
            value = internal_values[owners[face_i]]
        else:
            value = internal_values

        weighted_sum += value * area
        area_sum += area

    if area_sum <= 0:
        raise ValueError(f"Patch {patch_name!r} has zero area")
    return weighted_sum / area_sum, area_sum


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "time",
                "p_upstream_kinematic",
                "p_downstream_kinematic",
                "delta_p_kinematic",
                "delta_p_pa",
                "upstream_area",
                "downstream_area",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)


def plot_pressure_drop(path, rows):
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
    import matplotlib.pyplot as plt

    times = [row["time"] for row in rows]
    delta_p = [row["delta_p_pa"] for row in rows]

    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(8, 4.8))
    plt.plot(times, delta_p, marker="o", linewidth=1.8)
    plt.xlabel("Pseudo-time / iteration time [s]")
    plt.ylabel("Area-weighted pressure rise [Pa]")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(path, dpi=160)
    plt.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", default=".", help="OpenFOAM case directory")
    parser.add_argument("--upstream-patch", default="inlet")
    parser.add_argument("--downstream-patch", default="outlet")
    parser.add_argument("--rho", type=float, default=1.204, help="Density used to convert kinematic pressure to Pa")
    parser.add_argument("--csv", default="results/pressure_drop.csv")
    parser.add_argument("--plot", default="results/pressure_drop.png")
    args = parser.parse_args()

    case_dir = Path(args.case).resolve()
    poly_mesh = case_dir / "constant" / "polyMesh"
    points = read_points(poly_mesh / "points")
    faces = read_faces(poly_mesh / "faces")
    owners = read_label_list(poly_mesh / "owner")
    patches = read_boundary(poly_mesh / "boundary")

    for patch_name in (args.upstream_patch, args.downstream_patch):
        if patch_name not in patches:
            raise SystemExit(f"Patch {patch_name!r} not found in {poly_mesh / 'boundary'}")

    rows = []
    for time_dir in numeric_time_dirs(case_dir):
        field_path = time_dir / "p"
        if not field_path.exists():
            continue
        internal_values = read_internal_scalar_field(field_path)
        upstream_p, upstream_area = patch_area_weighted_pressure(
            field_path, args.upstream_patch, patches[args.upstream_patch], points, faces, owners, internal_values
        )
        downstream_p, downstream_area = patch_area_weighted_pressure(
            field_path, args.downstream_patch, patches[args.downstream_patch], points, faces, owners, internal_values
        )
        delta_p = upstream_p - downstream_p
        rows.append(
            {
                "time": float(time_dir.name),
                "p_upstream_kinematic": upstream_p,
                "p_downstream_kinematic": downstream_p,
                "delta_p_kinematic": delta_p,
                "delta_p_pa": args.rho * delta_p,
                "upstream_area": upstream_area,
                "downstream_area": downstream_area,
            }
        )

    if not rows:
        raise SystemExit(f"No written pressure fields found in {case_dir}")

    write_csv(case_dir / args.csv, rows)
    plot_pressure_drop(case_dir / args.plot, rows)

    final = rows[-1]
    print(f"Wrote {case_dir / args.csv}")
    print(f"Wrote {case_dir / args.plot}")
    print(
        "Latest: "
        f"time={final['time']:.9g}, "
        f"delta_p={final['delta_p_pa']:.6g} Pa "
        f"({final['delta_p_kinematic']:.6g} m2/s2)"
    )


if __name__ == "__main__":
    main()
