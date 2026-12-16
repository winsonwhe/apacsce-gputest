#!/usr/bin/env bash
# Install gputest dependencies and configure SSH after the repository is cloned.
#
# Run this script from the apacsce-gputest repository root. It supports Oracle
# Linux/RHEL-family and Ubuntu/Debian-family systems.

set -euo pipefail

if [[ "${GPUTEST_GPU_TOOLS_WORKER:-0}" == "1" ]]; then
  SCRIPT_DIR="${PWD}"
else
  SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
fi
SSH_DIR="${HOME}/.ssh"
SSH_KEY="${SSH_DIR}/id_rsa"
HOST_FILE="all_gpu_nodes.txt"
VENV_DIR=".venv"

usage() {
  cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Install and configure gputest. With no options, all modules run in order.

Modules:
  -d, --system-deps   Install OS packages required by Python and GPU builds.
  -g, --gpu-tools     Build GPU tools under /opt, include gpu-burn, cuda-stream, nvbandwidth and gpu-fryer;
                      Set GIT_IPV6=1 when GitHub must be reached over IPv6;
                      set GIT_IPV6_ADDRESS when the node cannot resolve AAAA.
  -p, --python        Create/update .venv, install Python dependencies, pytest and Ruff, then run checks.
  -s, --ssh           Collect the SSH key and all_gpu_nodes.txt, then run setup-ssh.
  --control-plane     Skip local GPU builds; deploy selected modules to GPU nodes.
  -a, --all           Run all modules (the default).
  -h, --help          Show this help and exit.

Environment:
  CUDA_ARCH=sm_86 ./install.sh --gpu-tools  # optional BabelStream architecture override
  NVCC_PATH=/usr/local/cuda-13.2/bin/nvcc ./install.sh --gpu-tools
  A GPU-less host is detected as a control plane automatically; local GPU builds
  are skipped and, when requested, run on the hosts in all_gpu_nodes.txt.

Control-plane installation (for a jump host without a GPU):
  ./install.sh --control-plane --system-deps --python --ssh --gpu-tools
    prepares the control host and builds GPU tools on every host in
    all_gpu_nodes.txt; the jump host does not need CUDA or nvidia-smi.

Examples:
  ./install.sh                 # install everything
  ./install.sh --system-deps   # install only OS packages
  ./install.sh --gpu-tools     # install only GPU tools (requires CUDA/nvcc)
  ./install.sh --python --ssh  # prepare Python and configure SSH
EOF
}

DO_SYSTEM=0
DO_GPU_TOOLS=0
DO_PYTHON=0
DO_SSH=0
CONTROL_PLANE=0
GPULESS_HOST=0
if [[ "${GPUTEST_GPU_TOOLS_WORKER:-0}" == "1" ]]; then
  DO_GPU_TOOLS=1
elif [[ "$#" -eq 0 ]]; then
  DO_SYSTEM=1
  DO_GPU_TOOLS=1
  DO_PYTHON=1
  DO_SSH=1
fi
while [[ "$#" -gt 0 ]]; do
  case "$1" in
    -d|--system-deps) DO_SYSTEM=1 ;;
    -g|--gpu-tools) DO_GPU_TOOLS=1 ;;
    -p|--python) DO_PYTHON=1 ;;
    -s|--ssh) DO_SSH=1 ;;
    --control-plane) CONTROL_PLANE=1 ;;
    -a|--all)
      DO_SYSTEM=1
      DO_GPU_TOOLS=1
      DO_PYTHON=1
      DO_SSH=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

if [[ "${GPUTEST_GPU_TOOLS_WORKER:-0}" != "1" && \
      ( ! -f "${SCRIPT_DIR}/requirements.txt" || ! -d "${SCRIPT_DIR}/gputest" ) ]]; then
  echo "[ERROR] Run install.sh from a cloned apacsce-gputest repository." >&2
  exit 1
fi
cd "${SCRIPT_DIR}"

echo "[INFO] Repository: ${SCRIPT_DIR}"

# A jump host may have neither the NVIDIA driver nor CUDA installed.  Detect
# that case before running any GPU build logic and treat the host as a control
# plane automatically.  The worker invocation used below sets
# GPUTEST_GPU_TOOLS_WORKER=1, so remote GPU nodes always build locally even if
# the controller cannot enumerate a GPU.
if [[ "${GPUTEST_GPU_TOOLS_WORKER:-0}" != "1" ]]; then
  local_gpu_count=""
  if command -v nvidia-smi >/dev/null 2>&1; then
    local_gpu_count="$(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null || true)"
  fi
  if [[ -z "${local_gpu_count//[[:space:]]/}" ]]; then
    GPULESS_HOST=1
    if (( ! CONTROL_PLANE )); then
      CONTROL_PLANE=1
    fi
    echo "[INFO] No local NVIDIA GPU detected; treating this host as a control plane and skipping local GPU tool builds."
  fi
fi

if (( DO_SYSTEM )); then
  if [[ ! -f /etc/os-release ]]; then
    echo "[ERROR] Cannot detect the operating system (/etc/os-release is missing)." >&2
    exit 1
  fi
  # shellcheck source=/dev/null
  . /etc/os-release
  OS_ID="${ID:-unknown}"
  OS_ID_LIKE="${ID_LIKE:-}"
  OS_PRETTY_NAME="${PRETTY_NAME:-unknown}"

  case "${OS_ID}" in
    ubuntu|debian)
      PKG_MGR="apt-get"
      VENV_PACKAGES=(python3-pip python3-venv)
      ;;
    rhel|centos|rocky|almalinux|ol|oraclelinux|fedora)
      if command -v dnf >/dev/null 2>&1; then PKG_MGR="dnf"; else PKG_MGR="yum"; fi
      VENV_PACKAGES=(python3-pip)
      ;;
    *)
      case "${OS_ID_LIKE}" in
        *rhel*|*fedora*)
          if command -v dnf >/dev/null 2>&1; then PKG_MGR="dnf"; else PKG_MGR="yum"; fi
          VENV_PACKAGES=(python3-pip)
          ;;
        *debian*)
          PKG_MGR="apt-get"
          VENV_PACKAGES=(python3-pip python3-venv)
          ;;
        *)
          echo "[ERROR] Unsupported OS: ${OS_PRETTY_NAME} (id=${OS_ID})" >&2
          exit 1
          ;;
      esac
      ;;
  esac

  BUILD_PACKAGES=(git make cmake cargo curl lrzsz)
  if (( CONTROL_PLANE )); then
    BUILD_PACKAGES=(git curl)
  fi
  echo "[INFO] Detected OS: ${OS_PRETTY_NAME} (package manager: ${PKG_MGR})"
  if [[ "${PKG_MGR}" == "apt-get" ]]; then
    sudo apt-get update
    sudo apt-get install -y "${VENV_PACKAGES[@]}" "${BUILD_PACKAGES[@]}"
  else
    sudo "${PKG_MGR}" install -y "${VENV_PACKAGES[@]}" "${BUILD_PACKAGES[@]}"
  fi
fi

detect_cuda_arch() {
  if [[ -n "${CUDA_ARCH:-}" ]]; then
    printf '%s\n' "${CUDA_ARCH}"
    return
  fi
  local caps cap arch=""
  if ! caps="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null)" || [[ -z "${caps}" ]]; then
    echo "[ERROR] Cannot detect GPU compute capability with nvidia-smi; set CUDA_ARCH explicitly." >&2
    return 1
  fi
  while IFS= read -r cap; do
    cap="${cap//[[:space:]]/}"
    if [[ ! "${cap}" =~ ^([0-9]+)\.([0-9]+)$ ]]; then
      echo "[ERROR] Invalid GPU compute capability: ${cap}" >&2
      return 1
    fi
    cap="sm_${BASH_REMATCH[1]}${BASH_REMATCH[2]}"
    if [[ -n "${arch}" && "${arch}" != "${cap}" ]]; then
      echo "[ERROR] Mixed GPU compute capabilities are not supported by this BabelStream build." >&2
      return 1
    fi
    arch="${cap}"
  done <<< "${caps}"
  printf '%s\n' "${arch}"
}

install_gpu_tools() {
  local name="$1"
  local source_dir="$2"
  local repository="$3"
  local binary="$4"
  local build_type="$5"

  local babelstream_arch=""
  if [[ "${name}" == "cuda-stream" ]]; then
    babelstream_arch="$(detect_cuda_arch)" || return 1
    echo "[INFO] Building BabelStream for ${babelstream_arch}."
  elif command -v "${name}" >/dev/null 2>&1; then
    echo "[INFO] ${name} already available at $(command -v "${name}"); skipping installation."
    return
  elif [[ -x "${binary}" ]]; then
    echo "[INFO] ${name} already exists at ${binary}; skipping installation."
    sudo ln -sf "${binary}" "/usr/local/bin/${name}"
    return
  fi
  local nvcc_path="${NVCC_PATH:-$(command -v nvcc 2>/dev/null || true)}"
  if [[ -z "${nvcc_path}" && -x /usr/local/cuda/bin/nvcc ]]; then
    nvcc_path=/usr/local/cuda/bin/nvcc
  fi
  if [[ -z "${nvcc_path}" ]]; then
    for candidate in /usr/local/cuda-*/bin/nvcc; do
      if [[ -x "${candidate}" ]]; then
        nvcc_path="${candidate}"
        break
      fi
    done
  fi
  if [[ -z "${nvcc_path}" ]]; then
    echo "[ERROR] nvcc is required to build ${name}; install CUDA and rerun install.sh." >&2
    exit 1
  fi
  if [[ "${build_type}" == "cargo" ]]; then
    if ! command -v rustup >/dev/null 2>&1; then
      if ! command -v curl >/dev/null 2>&1; then
        echo "[ERROR] curl is required to install Rustup; run ./install.sh --system-deps first." >&2
        exit 1
      fi
      echo "[INFO] Rustup is not installed; installing it from the official Rust installer."
      curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --profile minimal --default-toolchain none
      export PATH="${HOME}/.cargo/bin:${PATH}"
    fi
    if ! command -v rustup >/dev/null 2>&1; then
      echo "[ERROR] gpu-fryer requires Rustup; install Rustup and rerun ./install.sh --gpu-tools." >&2
      exit 1
    fi
    echo "[INFO] Installing and using Rust toolchain 1.85.0 for ${name}."
    rustup toolchain install 1.85.0
    local cargo_cmd
    cargo_cmd="$(rustup which cargo --toolchain 1.85.0)"
  else
    local cargo_cmd=""
  fi

  echo "[INFO] Installing ${name} under ${source_dir}"
  if [[ ! -d "${source_dir}/.git" ]]; then
    if [[ -e "${source_dir}" ]]; then
      echo "[ERROR] ${source_dir} exists but is not a Git checkout; remove it or choose another path." >&2
      exit 1
    fi
    local -a git_clone=(git clone --depth 1)
    if [[ "${GIT_IPV6:-0}" == "1" && "${repository}" == https://github.com/* ]]; then
      if ! command -v getent >/dev/null 2>&1; then
        echo "[ERROR] GIT_IPV6=1 requires getent to resolve GitHub's IPv6 address." >&2
        return 1
      fi
      local github_ipv6
      github_ipv6="${GIT_IPV6_ADDRESS:-}"
      if [[ -z "${github_ipv6}" ]]; then
        github_ipv6="$(getent ahostsv6 github.com | awk '$1 ~ /:/ {print $1; exit}')"
      fi
      if [[ -z "${github_ipv6}" ]]; then
        echo "[ERROR] GIT_IPV6=1 but no IPv6 address was returned for github.com." >&2
        return 1
      fi
      # Keep github.com in the URL for TLS/SNI while pinning the connection
      # to the selected AAAA address.
      git_clone=(git -c "http.curloptResolve=github.com:443:${github_ipv6}" clone --depth 1)
      echo "[INFO] Cloning ${repository} over IPv6 (${github_ipv6})."
    fi
    sudo "${git_clone[@]}" "${repository}" "${source_dir}"
  fi
  case "${build_type}" in
    make)
      local cuda_root="$(dirname "$(dirname "${nvcc_path}")")"
      sudo make -C "${source_dir}" \
        CUDAPATH="${cuda_root}" CUDA_HOME="${cuda_root}" CUDA_PATH="${cuda_root}"
      ;;
    cmake)
      if [[ ! -f "${source_dir}/CMakeLists.txt" ]]; then
        echo "[ERROR] ${name} source checkout is incomplete: ${source_dir}/CMakeLists.txt is missing." >&2
        return 1
      fi
      # Use an explicitly typed cache entry.  This prevents an empty MODEL
      # value left by an interrupted first configure from being reused.
      local cmake_args=(-DCMAKE_CUDA_COMPILER="${nvcc_path}" -DMODEL:STRING=cuda)
      if [[ "${name}" == "cuda-stream" ]]; then
        cmake_args+=(-DCUDA_ARCH:STRING="${babelstream_arch}")
      fi
      echo "[INFO] Configuring ${name} with MODEL=cuda."
      sudo cmake -S "${source_dir}" -B "${source_dir}/build" "${cmake_args[@]}"
      if [[ "${name}" == "cuda-stream" ]]; then
        sudo cmake --build "${source_dir}/build" --clean-first -j "$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)"
      else
        sudo cmake --build "${source_dir}/build" -j "$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)"
      fi
      ;;
    cargo)
      local cargo_bin_dir="$(dirname "${cargo_cmd}")"
      local rustc_path="${cargo_bin_dir}/rustc"
      if [[ ! -x "${rustc_path}" ]]; then
        echo "[ERROR] Rust 1.85.0 rustc was not found beside ${cargo_cmd}." >&2
        exit 1
      fi
      echo "[INFO] Using $(${cargo_cmd} --version) and $(${rustc_path} --version)."
      sudo chown -R "$(id -u):$(id -g)" "${source_dir}"
      PATH="${cargo_bin_dir}:${PATH}" RUSTC="${rustc_path}" \
        RUSTUP_TOOLCHAIN=1.85.0 "${cargo_cmd}" install \
        --path "${source_dir}" --root "${source_dir}"
      ;;
    *)
      echo "[ERROR] Unknown build type for ${name}: ${build_type}" >&2
      exit 1
      ;;
  esac
  if [[ ! -x "${binary}" ]]; then
    echo "[ERROR] Build completed but ${name} was not found at ${binary}." >&2
    exit 1
  fi
  sudo ln -sf "${binary}" "/usr/local/bin/${name}"
  echo "[INFO] Installed ${name} at ${binary}"
}

if (( DO_GPU_TOOLS )) && (( CONTROL_PLANE )); then
  echo "[INFO] Control plane: skipping local GPU tool builds."
elif (( DO_GPU_TOOLS )); then
  install_gpu_tools "gpu_burn" "/opt/gpu-burn" \
    "https://github.com/wilicc/gpu-burn.git" "/opt/gpu-burn/gpu_burn" make
  install_gpu_tools "cuda-stream" "/opt/BabelStream" \
    "https://github.com/UoB-HPC/BabelStream.git" "/opt/BabelStream/build/cuda-stream" cmake
  install_gpu_tools "nvbandwidth" "/opt/nvbandwidth" \
    "https://github.com/NVIDIA/nvbandwidth.git" "/opt/nvbandwidth/build/nvbandwidth" cmake
  install_gpu_tools "gpu-fryer" "/opt/gpu-fryer" \
    "https://github.com/huggingface/gpu-fryer.git" "/opt/gpu-fryer/bin/gpu-fryer" cargo
fi

if (( DO_SSH )); then
  mkdir -p "${SSH_DIR}"
  sudo chmod 700 "${SSH_DIR}"
  if [[ -f "${SSH_KEY}" ]]; then
    sudo chmod 400 "${SSH_KEY}"
    echo "[INFO] ${SSH_KEY} already exists; keeping it."
  else
    echo "Paste the PEM private key for the test nodes, then press Ctrl+D:"
    cat > "${SSH_KEY}"
    chmod 400 "${SSH_KEY}"
    echo "[INFO] Private key saved to ${SSH_KEY}"
  fi

  if [[ -s "${HOST_FILE}" ]]; then
    echo "[INFO] Using existing non-empty host list ${HOST_FILE}; skipping input."
    echo "[INFO] Existing host list:"
    cat "${HOST_FILE}"
  else
    cat <<'EOF'
Enter the GPU nodes for all_gpu_nodes.txt, one node per line.

Example: different SSH users per host
  opc@192.0.2.10
  ubuntu@192.0.2.11
  admin@192.0.2.12

Example: use the default user for hosts without an explicit user
  192.0.2.10
  192.0.2.11
  ubuntu@192.0.2.12

Paste your GPU nodes list now, then press Ctrl+D:
EOF
    cat > "${HOST_FILE}"
    echo "[INFO] Saved host list to ${HOST_FILE}"
  fi
fi

if (( DO_PYTHON )); then
  if [[ ! -d "${VENV_DIR}" ]]; then
    echo "[INFO] Creating Python virtualenv in ${VENV_DIR}"
    python3 -m venv "${VENV_DIR}"
  fi
  # shellcheck disable=SC1091
  source "${VENV_DIR}/bin/activate"
  python3 -m pip install --upgrade pip
  python3 -m pip install -r requirements.txt
  python3 -m pip install pytest ruff

  if (( GPULESS_HOST )); then
    echo "[INFO] No local NVIDIA GPU detected; skipping local pytest and Ruff checks on the jump host."
  else
    python3 -m pytest -q
    python3 -m ruff check .
  fi
fi

if (( DO_SSH )); then
  python3 -m gputest.cli setup-ssh \
    --hostfile "${HOST_FILE}" \
    --user ubuntu \
    --private-key "${SSH_KEY}"
fi

# Install the same requested dependencies on every node in the inventory.
# This runs after setup-ssh in the default flow so the shared key and host keys
# are ready before remote commands are issued.
if (( DO_SYSTEM )); then
  if [[ ! -s "${HOST_FILE}" ]]; then
    echo "[ERROR] ${HOST_FILE} is required to install dependencies on all GPU nodes." >&2
    exit 1
  fi

  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%%#*}"
    for entry in ${line//,/ }; do
      [[ -z "${entry}" ]] && continue
      if [[ "${entry}" == *@* ]]; then
        target="${entry}"
      else
        target="ubuntu@${entry}"
      fi
      echo "[INFO] Installing requested dependencies on ${target}"
      ssh -o BatchMode=yes "${target}" 'bash -s' -- \
        <<'REMOTE_INSTALL'
set -euo pipefail
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian)
    sudo apt-get update
    sudo apt-get install -y git make cmake curl
    ;;
  rhel|centos|rocky|almalinux|ol|oraclelinux|fedora)
    pkg_mgr=dnf
    command -v dnf >/dev/null 2>&1 || pkg_mgr=yum
    sudo "${pkg_mgr}" install -y git make cmake curl
    ;;
  *)
    echo "Unsupported remote OS: ${PRETTY_NAME:-unknown} (id=${ID:-unknown})" >&2
    exit 1
    ;;
esac
if ! command -v rustup >/dev/null 2>&1; then
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | sh -s -- -y --profile minimal --default-toolchain none
  export PATH="${HOME}/.cargo/bin:${PATH}"
fi
rustup toolchain install 1.85.0
rustup run 1.85.0 cargo --version
REMOTE_INSTALL
    done
  done < "${HOST_FILE}"
fi

if (( DO_GPU_TOOLS )) && [[ "${GPUTEST_GPU_TOOLS_WORKER:-0}" != "1" ]]; then
  if [[ ! -s "${HOST_FILE}" ]]; then
    echo "[ERROR] ${HOST_FILE} is required to build GPU tools on all GPU nodes." >&2
    exit 1
  fi
  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%%#*}"
    for entry in ${line//,/ }; do
      [[ -z "${entry}" ]] && continue
      if [[ "${entry}" == *@* ]]; then
        target="${entry}"
      else
        target="ubuntu@${entry}"
      fi
      echo "[INFO] Building GPU tools on ${target}"
      ssh -o BatchMode=yes "${target}" "GPUTEST_GPU_TOOLS_WORKER=1 GIT_IPV6=${GIT_IPV6:-0} GIT_IPV6_ADDRESS=${GIT_IPV6_ADDRESS:-} bash -s" < "${BASH_SOURCE[0]}"
    done
  done < "${HOST_FILE}"
fi
