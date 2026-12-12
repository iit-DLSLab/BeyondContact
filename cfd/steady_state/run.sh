#!/bin/bash
set -e

usage() {
    echo "Usage: ./run.sh [--mesh | --clean | --sim | --export | --view | --all] [--U0 <val>] [--d0 <val>] [--end <val>] [--wint <val>] [--prefix <name>]"
    echo "  --mesh   - run blockMesh only"
    echo "  --clean  - remove old simulation data"
    echo "  --sim    - remove old simulation data and run simpleFoam"
    echo "  --export - run export.py only"
    echo "  --view   - run ParaView"
    echo "  --all    - run full pipeline"
    echo ""
    echo "  --U0    <val>  nozzle exit velocity (m/s)      (default: 27.3)"
    echo "  --d0    <val>  nozzle exit diameter (m)        (default: 0.04)"
    echo "  --end   <val>  simulation end time (s)         (default: 1)"
    echo "  --wint  <val>  write interval (iterations)     (default: 10)"
    echo "  --prefix <name> save CFD exports to results/cfd/<name>"
    exit 1
}

# --- defaults ---
U0=27.3
d0=0.04
END=1
WINT=10
PREFIX=""
PARAMS_SET=0
COMMAND=""

# --- parse arguments ---
while [[ $# -gt 0 ]]; do
    case "$1" in
        --mesh|--clean|--sim|--export|--view|--all)
            COMMAND="$1"
            shift
            ;;
        --U0)
            U0="$2"
            PARAMS_SET=1
            shift 2
            ;;
        --d0)
            d0="$2"
            PARAMS_SET=1
            shift 2
            ;;
        --end)
            END="$2"
            PARAMS_SET=1
            shift 2
            ;;
        --wint)
            WINT="$2"
            PARAMS_SET=1
            shift 2
            ;;
        --prefix)
            if [[ $# -lt 2 || -z "$2" || "$2" == --* ]]; then
                echo "Error: --prefix requires a folder name." >&2
                exit 2
            fi
            PREFIX="$2"
            shift 2
            ;;
        *)
            echo "Error: unrecognised flag '$1'."
            usage
            ;;
    esac
done

if [[ -z "$COMMAND" ]]; then
    echo "Error: please provide a command flag."
    usage
fi

# --- patch all case files with the given U0 / d0 ---
patch_params() {
    echo "Patching parameters: U0=$U0 m/s, d0=$d0 m, endTime=$END, writeInterval=$WINT"

    read -r r0 k eps < <(python3 - <<EOF
import math
U0, d0 = $U0, $d0
r0  = d0 / 2
I   = 0.05                               # turbulence intensity
k   = 1.5 * (U0 * I) ** 2               # turbulent kinetic energy [m²/s²]
C_mu = 0.09
l   = 0.07 * d0                          # turbulence length scale [m]
eps = (C_mu ** 0.75) * (k ** 1.5) / l   # dissipation rate [m²/s³]
print(f"{r0:.6f} {k:.4f} {eps:.4f}")
EOF
)
    echo "  → r0=$r0 m | k=$k m²/s² | epsilon=$eps m²/s³"

    # 0/U — C++ snippet inside codedFixedValue
    sed -i "s/\(const scalar U0[ ]*=[ ]*\)[0-9][0-9.]*/\1$U0/" 0/U
    sed -i "s/\(const scalar r0[ ]*=[ ]*\)[0-9][0-9.]*/\1$r0/" 0/U

    # 0/k — all occurrences of "uniform <number>"
    sed -i "s/uniform [0-9][0-9.]*/uniform $k/g" 0/k

    # 0/epsilon — all occurrences of "uniform <number>"
    sed -i "s/uniform [0-9][0-9.]*/uniform $eps/g" 0/epsilon

    # system/blockMeshDict — scale line
    sed -i "s/^scale [0-9][0-9.]*;/scale $d0;/" system/blockMeshDict

    # export.py — top-level scalar assignments
    sed -i "s/^\(D0\s*=\s*\)[0-9][0-9.]*/\1$d0/" scripts/export.py
    sed -i "s/^\(U0\s*=\s*\)[0-9][0-9.]*/\1$U0/" scripts/export.py
    sed -i "s/^\(TIME_DIR\s*=\s*\)\"[0-9]*\"/\1\"$END\"/" scripts/export.py

    # analysis.py — top-level scalar assignments
    sed -i "s/^\(D0\s*=\s*\)[0-9][0-9.]*/\1$d0/" scripts/analysis.py
    sed -i "s/^\(U0\s*=\s*\)[0-9][0-9.]*/\1$U0/" scripts/analysis.py

    # system/controlDict — endTime and writeInterval
    sed -i "s/^\(endTime\s*\)[0-9][0-9]*;/\1$END;/" system/controlDict
    sed -i "s/^\(writeInterval\s*\)[0-9][0-9]*;/\1$WINT;/" system/controlDict
}

# --- remove all numeric time directories except 0 ---
clean_results() {
    for d in */; do
        d="${d%/}"
        if [[ "$d" =~ ^[0-9]+(\.[0-9]+)?$ ]] && [[ "$d" != "0" ]]; then
            echo "Removing $d/"
            rm -rf "$d/"
        fi
    done
    rm -rf dynamicCode/
    # rm -rf results/
    rm -f simpleFoam.log
}

run_export() {
    if [[ -n "$PREFIX" ]]; then
        python3 scripts/export.py --prefix "$PREFIX"
    else
        python3 scripts/export.py
    fi
}

# --- execute command ---
case "$COMMAND" in
    --mesh)
        patch_params
        blockMesh
        ;;
    --clean)
        clean_results
        ;;
    --sim)
        patch_params
        clean_results
        foamRun -solver incompressibleFluid 2>&1 | tee simpleFoam.log
        ;;
    --export)
        if [[ "$PARAMS_SET" -eq 1 ]]; then
            patch_params
        fi
        run_export
        ;;
    --view)
        paraFoam
        ;;
    --all)
        patch_params
        clean_results
        blockMesh
        foamRun -solver incompressibleFluid 2>&1 | tee simpleFoam.log
        run_export
        ;;
esac
