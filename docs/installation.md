# Installation

## Python-only setup

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python3 -m pytest -q
```

## Installer modules

`install.sh` must run from an existing checkout. It supports:

- `--system-deps`: install OS packages.
- `--python`: create/update `.venv`, install Python dependencies, pytest and Ruff.
- `--gpu-tools`: build configured GPU tools under `/opt`.
- `--ssh`: configure shared-key SSH and collect `all_gpu_nodes.txt`.
- `--control-plane`: treat the current host as a GPU-less jump host; skip local GPU-tool builds while retaining remote installation on hosts in `all_gpu_nodes.txt`.

For IPv6-only GPU nodes whose Git client does not select a usable GitHub
address automatically, set `GIT_IPV6=1`. The installer resolves a GitHub AAAA
record and passes it to Git/libcurl while retaining `github.com` for TLS/SNI:

```bash
GIT_IPV6=1 ./install.sh --control-plane --gpu-tools
```

The setting is forwarded to remote GPU-tool workers. If the node has IPv6
connectivity but its DNS resolver cannot return AAAA records, provide an
address observed with `curl --resolve`, for example:

```bash
GIT_IPV6=1 \
GIT_IPV6_ADDRESS=2606:50c0:8000::154 \
./install.sh --control-plane --gpu-tools
```

This requires a working IPv6 route to TCP port 443; test with `curl -6` first.
- `--all`: run every module (the default with no arguments).

From a jump host without CUDA or a GPU, use:

```bash
./install.sh --control-plane --system-deps --python --ssh --gpu-tools
```

This prepares Python, Git, curl and SSH locally, then installs build dependencies and builds GPU tools on every GPU node in the inventory. The jump host does not need `nvidia-smi`, `nvcc`, or CUDA; GPU nodes need CUDA installed beforehand. `install.sh` automatically treats a host with no enumerated NVIDIA GPU as a control plane, skips local GPU tool builds, and skips local `pytest`/Ruff checks; use `--control-plane` to force the control-plane behavior. Run the checks on a GPU node or another prepared development host. For control-plane setup alone, use `./install.sh --control-plane --python --ssh`.

Hardware validation also needs the driver/CUDA, DCGM, `numactl`, iproute2, perftest, GNU `timeout`, MPI/UCX and nccl-tests as required by the selected checks. Configure paths and thresholds in `config/`.

Mock runs only need Python, PyYAML and the project test tools.
