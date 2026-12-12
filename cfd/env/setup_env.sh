#!/usr/bin/env bash

set -euo pipefail

ENV_NAME="beyond-contact"
ENVIRONMENT_FILE="environment.yml"
OPENFOAM_BASHRC="/opt/openfoam14/etc/bashrc"

echo "========================================"
echo " CFD environment setup"
echo "========================================"

# ------------------------------------------------------------
# Check operating system
# ------------------------------------------------------------

if [[ ! -f /etc/os-release ]]; then
    echo "Error: unable to identify the operating system."
    exit 1
fi

# shellcheck disable=SC1091
source /etc/os-release

if [[ "${ID:-}" != "ubuntu" ]]; then
    echo "Error: this installation script supports Ubuntu only."
    echo "Detected operating system: ${PRETTY_NAME:-unknown}"
    exit 1
fi

case "${VERSION_ID:-}" in
    "22.04"|"24.04"|"26.04")
        ;;
    *)
        echo "Warning: OpenFOAM 14 packages officially target Ubuntu"
        echo "22.04, 24.04, and 26.04."
        echo "Detected Ubuntu version: ${VERSION_ID:-unknown}"
        ;;
esac

# ------------------------------------------------------------
# Install OpenFOAM 14 if it is not already installed
# ------------------------------------------------------------

if dpkg-query -W -f='${Status}' openfoam14 2>/dev/null \
    | grep -q "install ok installed"; then

    echo "OpenFOAM 14 is already installed."

else
    echo "Installing required repository-management tools..."

    sudo apt update
    sudo apt install -y \
        wget \
        ca-certificates \
        software-properties-common

    echo "Installing the OpenFOAM repository signing key..."

    wget -qO- https://dl.openfoam.org/gpg.key \
        | sudo tee /etc/apt/trusted.gpg.d/openfoam.asc >/dev/null

    echo "Removing older OpenFOAM repository definitions..."

    sudo rm -f /etc/apt/sources.list.d/*dl_openfoam_org*list

    echo "Adding the OpenFOAM repositories..."

    sudo add-apt-repository -y \
        "http://dl.openfoam.org/ubuntu main dev"

    # Ubuntu 26.04 may incorrectly request amd64v3 repository files.
    if [[ "${VERSION_ID:-}" == "26.04" ]]; then
        echo "Forcing amd64 repository architecture for Ubuntu 26.04..."

        sudo sed -i \
            's/^\(deb\).*\(http\)/\1 [arch=amd64] \2/' \
            /etc/apt/sources.list.d/*dl_openfoam_org*list
    fi

    echo "Installing OpenFOAM 14..."

    sudo apt update
    sudo apt install -y openfoam14
fi

# ------------------------------------------------------------
# Check Conda
# ------------------------------------------------------------

if ! command -v conda >/dev/null 2>&1; then
    echo ""
    echo "Error: Conda was not found."
    echo "Install Miniconda, Miniforge, or Anaconda first."
    exit 1
fi

if [[ ! -f "${ENVIRONMENT_FILE}" ]]; then
    echo "Error: ${ENVIRONMENT_FILE} was not found."
    echo "Run this script from the directory containing the YAML file."
    exit 1
fi

# ------------------------------------------------------------
# Create or update the Conda environment
# ------------------------------------------------------------

if conda env list \
    | awk '{print $1}' \
    | grep -qx "${ENV_NAME}"; then

    echo "Updating existing Conda environment: ${ENV_NAME}"

    conda env update \
        --name "${ENV_NAME}" \
        --file "${ENVIRONMENT_FILE}" \
        --prune
else
    echo "Creating Conda environment: ${ENV_NAME}"

    conda env create \
        --file "${ENVIRONMENT_FILE}"
fi

# ------------------------------------------------------------
# Add an activation hook for OpenFOAM
# ------------------------------------------------------------

CONDA_BASE="$(conda info --base)"
CONDA_ENV_PATH="${CONDA_BASE}/envs/${ENV_NAME}"
ACTIVATE_DIR="${CONDA_ENV_PATH}/etc/conda/activate.d"
ACTIVATE_SCRIPT="${ACTIVATE_DIR}/openfoam14.sh"

if [[ ! -f "${OPENFOAM_BASHRC}" ]]; then
    echo "Error: OpenFOAM initialization file was not found:"
    echo "${OPENFOAM_BASHRC}"
    exit 1
fi

mkdir -p "${ACTIVATE_DIR}"

cat > "${ACTIVATE_SCRIPT}" <<'EOF'
#!/usr/bin/env bash

OPENFOAM_BASHRC="/opt/openfoam14/etc/bashrc"

if [[ -f "${OPENFOAM_BASHRC}" ]]; then
    source "${OPENFOAM_BASHRC}"
else
    echo "Warning: ${OPENFOAM_BASHRC} was not found."
fi
EOF

chmod +x "${ACTIVATE_SCRIPT}"

echo ""
echo "========================================"
echo " Setup completed successfully"
echo "========================================"
echo ""
echo "Activate the environment with:"
echo ""
echo "    conda activate ${ENV_NAME}"
echo ""
echo "Then verify the installation with:"
echo ""
echo "    python --version"
echo "    python -c \"import numpy, scipy, matplotlib, fluidfoam; print('Python packages OK')\""
echo "    foamVersion"
echo "    which blockMesh"
echo ""