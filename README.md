# GPUTEST: GPU validation toolkit

[中文文档](README_CN.md) · [Detailed guide](docs/advanced-guide.md)

Validate NVIDIA GPU hosts with preflight, stress, bandwidth, DCGM, RDMA and NCCL checks. Python 3.10+ and PyYAML are required; mock mode runs without a GPU.

## Quick start

```bash
# List registered checks and their categories
python3 -m gputest.cli list

# Run the Ubuntu baseline matrix without GPU hardware
python3 -m gputest.cli run --sku a10 --level ubuntu_basic --mock

# Preview the extended matrix without executing workloads or SSH
python3 -m gputest.cli run --sku gb300 --level ubuntu_extended --dry-run

# Validate a customer image
python3 -m gputest.cli run --sku gb300 --level custom_image_extended --nodes host1,host2
```

Use `--tests check1,check2` to select checks explicitly. Use `--network-mode single_plane|multiplanar` when automatic IMDS detection is unavailable. Reports and raw command output are written under `results/`. See [running tests](docs/running-tests.md).

## Levels

| Level | Purpose |
|---|---|
| `ubuntu_basic` | Complete Ubuntu baseline matrix, including topology, board health, RDMA/NCCL, GPU and memory checks, DCGM r2, and low-cost health checks. |
| `ubuntu_extended` | `ubuntu_basic` plus RDMA read/send, 20-minute `gpu_burn`, IP/TCP/network inventory, mis-cabling and link-flapping checks; DCGM r3. |
| `custom_image_basic` | `image_inventory` and `tool_inventory` gates followed by `ubuntu_basic`. |
| `custom_image_extended` | `image_inventory` and `tool_inventory` gates followed by `ubuntu_extended`. |

See [level details](docs/levels.md).

## Test catalog

The controller and UI expose the same registry. The UI **Test catalog** groups checks by category and shows every level/SKU where each check is configured.

| Category | Checks |
|---|---|
| Environment and topology | `network_mode`, `placement` |
| Board checks | `nvidia_smi`, `software_versions`, `oca_version`, `numa_topology`, `numa_affinity`, `rdma_iface`, `rdma_link`, `gpu_topology`, `fabricmanager`, `imex`, `ssh_connectivity` |
| RDMA performance | `rdma_bw`, `gpudirect_rdma`, `gdr_perf`, `rdma_lat`, `rdma_read`, `rdma_send` |
| NCCL | `nccl_local_allreduce`, `nccl_local_alltoall`, `nccl_allreduce`, `nccl_alltoall` |
| GPU and memory | `gpu_fryer`, `nvbandwidth`, `babelstream`, `dcgmi`, `gpu_burn` |
| Rack BOM | `bom_inventory` |
| Additional health | `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle` |
| Network | `network_ping`, `tcp_bandwidth`, `nic_inventory`, `mis_cabling`, `link_flapping` |
| Image gate | `image_inventory`, `tool_inventory` |
| Optional diagnostics | `storage`, `lustre_client`, `filesystem_perf`, `object_storage`, `object_upload` |

Storage, Lustre, object storage and other site-specific checks are opt-in. See the [full catalog](docs/test-catalog.md).

`bom_inventory` is SKU-configurable. Set `skus.<sku>.bom.enabled: true` and add
the expected CPU, memory, NIC and NVMe fields in `config/skus/<sku>.yaml`; the
check is SKIP until a SKU BOM is enabled. The GB300 file contains a sample BOM
and mock fixture prefix that can be replaced with the deployed hardware values.

The configurable fields are `rack_max_hosts`, `cpu_sockets`, `cpu_cores_total`,
`memory_bytes`, `<role>_count`, `<role>_pattern`, `<role>_speed_gbps` for
`rdma_nic`, `host_nic` and `smart_nic`, plus `nvme_count` and
`nvme_capacity_tb`. `fixture_prefix` selects mock files such as
`fixtures/lscpu_<prefix>.txt`.

## Install

```bash
git clone https://github.com/winsonwhe/apacsce-gputest.git
cd apacsce-gputest
./install.sh
```

Use `./install.sh --control-plane` on a GPU-less jump host when tools must be built on remote inventory nodes. See [installation details](docs/installation.md).
