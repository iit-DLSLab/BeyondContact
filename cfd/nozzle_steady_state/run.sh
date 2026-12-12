#!/bin/bash
set -e

usage() {
    echo "Usage: ./run.sh [--mesh | --clean | --sim | --pressure | --view | --all] [options]"
    echo "  --mesh        generate nozzle mesh with blockMesh"
    echo "  --clean       remove old simulation data"
    echo "  --sim         clean and run steady incompressible solver"
    echo "  --pressure    extract and plot pressure rise from written results"
    echo "  --view        run ParaView"
    echo "  --all         generate mesh, clean, run solver, and plot pressure rise"
    echo ""
    echo "Options:"
    echo "  --Uin <val>        inlet velocity [m/s]              (default: 15.0)"
    echo "  --din <val>        nozzle inlet diameter [m]         (default: 0.10)"
    echo "  --dout <val>       nozzle outlet diameter [m]        (default: 0.05)"
    echo "  --length <val>     nozzle length [m]                 (default: 0.20)"
    echo "  --downstream <val> downstream air domain length [m]  (default: 50*dout - length)"
    echo "  --farfield <val>   farfield radius [m]               (default: 15*dout)"
    echo "  --end <val>        pseudo-time end for simpleFoam    (default: 1)"
    echo "  --wint <val>       write interval                    (default: 10)"
    echo "  --ambient-k <val>  backflow/ambient k [m2/s2]        (default: 1e-4)"
    echo "  --ambient-epsilon <val> backflow/ambient epsilon [m2/s3] (default: 1e-5)"
    echo "  --rho <val>        density for pressure conversion [kg/m3] (default: 1.204)"
    exit 1
}

UIN=15.0
DIN=0.10
DOUT=0.05
LNOZZLE=0.20
DOWNSTREAM=""
FARFIELD=""
END=1
WINT=10
AMBIENT_K=1e-4
AMBIENT_EPS=1e-5
RHO=1.204
COMMAND=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --mesh|--clean|--sim|--pressure|--view|--all)
            COMMAND="$1"
            shift
            ;;
        --Uin)
            UIN="$2"
            shift 2
            ;;
        --din)
            DIN="$2"
            shift 2
            ;;
        --dout)
            DOUT="$2"
            shift 2
            ;;
        --length)
            LNOZZLE="$2"
            shift 2
            ;;
        --downstream)
            DOWNSTREAM="$2"
            shift 2
            ;;
        --farfield)
            FARFIELD="$2"
            shift 2
            ;;
        --end)
            END="$2"
            shift 2
            ;;
        --wint)
            WINT="$2"
            shift 2
            ;;
        --ambient-k)
            AMBIENT_K="$2"
            shift 2
            ;;
        --ambient-epsilon)
            AMBIENT_EPS="$2"
            shift 2
            ;;
        --rho)
            RHO="$2"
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

patch_params() {
    read -r downstream farfield < <(python3 - <<EOF
dout = $DOUT
length = $LNOZZLE
downstream = "$DOWNSTREAM"
farfield = "$FARFIELD"
downstream = float(downstream) if downstream else 50.0 * dout - length
farfield = float(farfield) if farfield else 15.0 * dout
if downstream <= 0:
    raise SystemExit("Computed downstream length is <= 0. Increase dout, reduce length, or pass --downstream.")
print(f"{downstream:.9g} {farfield:.9g}")
EOF
)

    echo "Patching nozzle case:"
    echo "  Uin=$UIN m/s | din=$DIN m | dout=$DOUT m | length=$LNOZZLE m"
    echo "  downstream=$downstream m | farfield=$farfield m | endTime=$END | writeInterval=$WINT"
    echo "  ambient backflow turbulence: k=$AMBIENT_K m2/s2 | epsilon=$AMBIENT_EPS m2/s3"

    read -r k eps < <(python3 - <<EOF
Uin, din = $UIN, $DIN
I = 0.05
k = 1.5 * (Uin * I) ** 2
C_mu = 0.09
l = 0.07 * din
eps = (C_mu ** 0.75) * (k ** 1.5) / l
print(f"{k:.6g} {eps:.6g}")
EOF
)
    echo "  inlet turbulence: k=$k m2/s2 | epsilon=$eps m2/s3"

    python3 scripts/generate_blockMeshDict.py \
        --din "$DIN" \
        --dout "$DOUT" \
        --length "$LNOZZLE" \
        --downstream "$downstream" \
        --farfield-radius "$farfield"

    foamDictionary 0/U -entry boundaryField/inlet/value -set "uniform ($UIN 0 0)"

    foamDictionary 0/k -entry internalField -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/inlet/value -set "uniform $k"
    foamDictionary 0/k -entry boundaryField/ambient/inletValue -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/ambient/value -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/outlet/inletValue -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/outlet/value -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/farfield/inletValue -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/farfield/value -set "uniform $AMBIENT_K"
    foamDictionary 0/k -entry boundaryField/nozzleWall/value -set "uniform $k"

    foamDictionary 0/epsilon -entry internalField -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/inlet/value -set "uniform $eps"
    foamDictionary 0/epsilon -entry boundaryField/ambient/inletValue -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/ambient/value -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/outlet/inletValue -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/outlet/value -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/farfield/inletValue -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/farfield/value -set "uniform $AMBIENT_EPS"
    foamDictionary 0/epsilon -entry boundaryField/nozzleWall/value -set "uniform $eps"

    sed -i "s/^\(endTime\s*\)[0-9][0-9.eE+-]*;/\1$END;/" system/controlDict
    sed -i "s/^\(writeInterval\s*\)[0-9][0-9.eE+-]*;/\1$WINT;/" system/controlDict
}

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
    --pressure)
        python3 scripts/pressure_drop.py --case . --rho "$RHO"
        ;;
    --view)
        paraFoam
        ;;
    --all)
        patch_params
        clean_results
        blockMesh
        foamRun -solver incompressibleFluid 2>&1 | tee simpleFoam.log
        python3 scripts/pressure_drop.py --case . --rho "$RHO"
        ;;
esac
