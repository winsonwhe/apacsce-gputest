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
python3 -m gputest.cli run --sku a10 --level ubuntu_basic --mock

# Preview the extended matrix without executing workloads or SSH
python3 -m gputest.cli run --sku gb300 --level ubuntu_extended --dry-run

# Validate standard ubuntu image
python3 -m gputest.cli run --sku gb300 --level ubuntu_extended --nodes host1,host2

# Validate a customer image
python3 -m gputest.cli run --sku gb300 --level custom_image_extended --nodes host1,host2
```

Use `--tests check1,check2` to select checks explicitly. Use `--network-mode single_plane|multiplanar` when automatic IMDS detection is unavailable. Reports and raw command output are written under `results/`. See [running tests](docs/running-tests.md).

## IPv6 testing

IPv6 checks are assigned to the extended levels. To run the dedicated IPv6
profile, pass `--ip-family ipv6`; this selects the IPv6 checks from
`config/base.yaml` instead of the default IPv4 profile:

```bash
# Single-host IPv6 configuration and connectivity checks
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6

# Multi-host IPv6 RDMA and NCCL checks
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 \
  --nodes host1,host2

# Preview the IPv6 commands without executing them
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 \
  --nodes host1,host2 --dry-run
```

Configure IPv6 inputs in `config/base.yaml` before running against hardware:
`ipv6.dns_names` for AAAA checks, `ipv6.connectivity_paths` for ping paths,
`ipv6.tcp_paths` for IPv6 iperf3, and `ipv6.oci_endpoints` for OCI HTTPS
probes. IPv6 RDMA and NCCL use the configured `rdma_perf.ipv6` and
`nccl.ipv6` options. RDMA and NCCL IPv6 checks require at least two hosts;
unset endpoints or thresholds are reported as SKIP or WARN according to the
individual check.

## Levels

| Level | Purpose |
|---|---|
| `ubuntu_basic` | Handover-manual onboarding checks covering topology, GPU, NUMA, RDMA, NCCL, local NVMe, bandwidth, stress and DCGM. |
| `ubuntu_extended` | `ubuntu_basic` plus project-specific BOM, service, kernel, PCIe, NVLink, clock, SSH, RDMA read/send, burn, network diagnostics and IPv6 validation. |
| `custom_image_basic` | `image_inventory` and `tool_inventory` gates followed by `ubuntu_basic`. |
| `custom_image_extended` | `image_inventory` and `tool_inventory` gates followed by `ubuntu_extended`. |

See [level details](docs/levels.md).

## Test catalog

The controller and UI expose the same registry. The UI **Test catalog** groups checks by category and shows every level/SKU where each check is configured.

| Category | Checks |
|---|---|
| Environment and topology | `network_mode` |
| Board checks | `nvidia_smi`, `software_versions`, `oca_version`, `numa_topology`, `numa_affinity`, `rdma_iface`, `rdma_link`, `gpu_topology`, `fabricmanager`, `imex`, `ssh_connectivity` |
| RDMA performance | `rdma_bw`, `gpudirect_rdma`, `gdr_perf`, `rdma_lat`, `rdma_read`, `rdma_send` |
| NCCL | `nccl_single_allreduce`, `nccl_single_alltoall`, `nccl_multi_allreduce`, `nccl_multi_alltoall` |
| IPv6 | `ipv6_config`, `ipv6_dns`, `ipv6_connectivity`, `ipv6_oci`, `ipv6_tcp_bandwidth`, `ipv6_rdma_perf`, `ipv6_nccl_multi_allreduce`, `ipv6_nccl_multi_alltoall` |
| GPU and memory | `gpu_fryer`, `nvbandwidth`, `babelstream`, `dcgmi`, `gpu_burn` |
| Hardware inventory | `cpu_inventory`, `memory_inventory`, `bom_nic_inventory`, `local_nvme`, `rack_capacity` |
| Additional health | `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle` |
| Network | `network_ping`, `tcp_bandwidth`, `nic_inventory`, `mis_cabling`, `link_flapping` |
| Image gate | `image_inventory`, `tool_inventory` |
| Optional diagnostics | `storage`, `lustre_client`, `filesystem_perf`, `object_storage`, `object_upload` |

Storage, Lustre, object storage and other site-specific checks are opt-in. See the [full catalog](docs/test-catalog.md).

The hardware inventory checks are SKU-configurable. Set
`skus.<sku>.bom.enabled: true` and add the expected CPU, memory, NIC and NVMe
fields in `config/skus/<sku>.yaml`; each check is SKIP until a SKU BOM is
enabled. `local_nvme` also checks `lsblk` device fields and NVMe SMART counters
for critical warnings, media errors and error-log entries. The GB300 file
contains a sample BOM and mock fixture prefix that can be replaced with the
deployed hardware values. `bom_inventory` remains only as a compatibility
aggregate for the split checks.

The configurable fields are `rack_max_hosts`, `cpu_sockets`, `cpu_cores_total`,
`memory_bytes`, `<role>_count`, `<role>_pattern`, `<role>_speed_gbps` for
`rdma_nic`, `host_nic` and `smart_nic`, plus `nvme_count` and
`nvme_capacity_tb`. `fixture_prefix` selects mock files such as
`fixtures/lscpu_<prefix>.txt`.


