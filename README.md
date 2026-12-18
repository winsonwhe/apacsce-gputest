# GPUTEST: GPU validation toolkit

[中文文档](README_CN.md) · [Detailed guide](docs/advanced-guide.md)

Validate NVIDIA GPU hosts with onboarding, stress, bandwidth, DCGM, RDMA and NCCL checks. Python 3.10+ and PyYAML are required; mock mode runs without a GPU.

## Install

```bash
git clone https://github.com/winsonwhe/apacsce-gputest.git
cd apacsce-gputest
./install.sh
```

Use `./install.sh --control-plane` on a GPU-less jump host when tools must be built on remote inventory nodes. See [installation details](docs/installation.md).

## Quick start

```bash
# List registered checks and their categories
python3 -m gputest.cli list

# Run the Ubuntu baseline matrix without GPU hardware
python3 -m gputest.cli run --sku a10 --level basic --mock

# Preview the extended matrix without executing workloads or SSH
python3 -m gputest.cli run --sku gb300 --level extended --dry-run

# Validate standard Ubuntu image
python3 -m gputest.cli run --sku gb300 --level extended --nodes host1,host2

# Validate a customer image
python3 -m gputest.cli run --sku gb300 --level custom_image_extended --nodes host1,host2
```

Use `--tests check1,check2` to select checks explicitly. Use `--network-mode single_plane|multiplanar` when automatic IMDS detection is unavailable. Reports and raw command output are written under `results/`. See [running tests](docs/running-tests.md).

## IP address family

IPv4 is the default; pass `--ip-family ipv6` for IPv6. For example:

```bash
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 --nodes host1,host2
python3 -m gputest.cli run --sku gb300 --tests network_ping,tcp_bandwidth --ip-family ipv4 --dry-run
```

Configure `ipv4` or `ipv6` OCI endpoints, and enable and configure `network_ping.paths` and `tcp_bandwidth.paths` with their `family` (`ipv4` or `ipv6`). TCP targets need a running iperf3 server. RDMA and NCCL require multiple hosts and family-appropriate network settings; IPv6 uses `rdma_perf.ipv6` and `nccl.ipv6`. Unconfigured optional checks SKIP and unset performance thresholds may WARN. IPv4 is not necessarily supported by an OCI multiplanar fabric; confirm the deployed fabric before selecting it.

## Levels

| Level | Purpose |
|---|---|
| `basic/ubuntu_basic` | Handover-manual onboarding checks covering topology, GPU, NUMA, RDMA, NCCL, local storage, bandwidth, stress and DCGM. |
| `extended/ubuntu_extended` | `basic` plus project-specific BOM, service, kernel, PCIe, NVLink, clock, SSH, RDMA read/send, burn, network diagnostics and IPv6 validation. |
| `custom_image_basic` | `image_inventory` and `tool_inventory` gates followed by `basic`. |
| `custom_image_extended` | `image_inventory` and `tool_inventory` gates followed by `extended`. |

See [level details](docs/levels.md).

## Test catalog

The controller and UI expose the same registry. The UI **Test catalog** groups checks by category and shows every level/SKU where each check is configured.

| Category | Checks |
|---|---|
| Environment and platform | `network_mode`, `cpu_inventory`, `memory_inventory`, `bom_nic_inventory`, `local_storage`, `local_nvme`, `rack_capacity`, `bom_inventory`, `numa_topology`, `numa_affinity`, `software_versions`, `oca_version`, `ssh_connectivity` |
| GPU health and diagnostics | `nvidia_smi`, `gpu_topology`, `fabricmanager`, `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle`, `dcgmi` |
| Network and fabric | `rdma_iface`, `rdma_link`, `nic_inventory`, `mis_cabling`, `link_flapping`, `network_config(v4 or v6)`, `network_oci(v4 or v6)`, `network_ping(v4 or v6)`, `tcp_bandwidth(v4 or v6)` |
| RDMA performance | `gpudirect_rdma`, `rdma_perf(v4 or v6)`, `rdma_bw(v4 or v6)`, `rdma_lat(v4 or v6)`, `rdma_read(v4 or v6)`, `rdma_send(v4 or v6)`, `gdr_perf(v4 or v6)` |
| GPU performance and stress | `gpu_burn`, `gpu_fryer`, `nvbandwidth`, `babelstream` |
| Distributed GPU communication | `nccl_single_allreduce`, `nccl_single_alltoall`, `nccl_multi_allreduce(v4 or v6)`, `nccl_multi_alltoall(v4 or v6)`, `imex` |
| Storage and data services | `storage`, `lustre_client`, `filesystem_perf`, `object_storage`, `object_upload` |
| Image and tools | `image_inventory`, `tool_inventory (nvidia-smi, numactl, dcgmi, ibv_devinfo in customed image)` |

Storage, Lustre, object storage and other site-specific checks are opt-in. See the [full catalog](docs/test-catalog.md).

The hardware inventory checks are SKU-configurable. Set
`skus.<sku>.bom.enabled: true` and add the expected CPU, memory, NIC and storage
fields in `config/skus/<sku>.yaml` to enable BOM comparisons. `local_storage`
always inventories physical disks through `lsblk`, including NVMe, SATA and SCSI
devices, and checks NVMe SMART counters
for critical warnings, media errors and error-log entries. The GB300 file
contains a sample BOM and mock fixture prefix that can be replaced with the
deployed hardware values. `bom_inventory` remains only as a compatibility
aggregate for the split checks.

The configurable fields are `rack_max_hosts`, `cpu_sockets`, `cpu_cores_total`,
`memory_bytes`, `<role>_count`, `<role>_pattern`, `<role>_speed_gbps` for
`rdma_nic`, `host_nic` and `smart_nic`, plus `storage_count` and
`storage_capacity_tb`, or alternative `storage_profiles` with per-profile
disk counts and total capacities (with `nvme_count` and `nvme_capacity_tb`
retained as legacy aliases). `fixture_prefix` selects mock files such as
`fixtures/lscpu_<prefix>.txt`.


