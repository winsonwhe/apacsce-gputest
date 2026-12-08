# Test catalog

All means the configured SKUs: A10, A100, H100, H200, L40S, B200, GB200,
B300 and GB300. The commands below show the main underlying commands; paths,
arguments and thresholds come from the selected files under `config/` (the legacy `config/` is the only supported configuration source), and discovery or telemetry can
run additional commands. A configured SKU is not a guarantee that its tools,
hardware capabilities or calibrated thresholds are available.

Run an individual check with `python3 -m gputest.cli run --sku <sku> --tests
<check>`; add `--nodes n1,n2` for checks marked multi-host and `--dry-run` to
preview commands. Use `python3 -m gputest.cli list` for the current registry.
The burn backends are available as separate test names: `--tests gpu_burn` uses
the configured `gpu_burn.backend` (default `gpu-burn`), while
`--tests gpu_fryer` explicitly selects Hugging Face `gpu-fryer`.
When either burn check is selected alone without `--level`, it defaults to
`basic` (2 minutes with the default configuration). An explicit `--level`
overrides this; other selections default to `extended`.

The tables group checks by purpose and roughly progress from inventory and
health checks to performance and multi-host workloads within each group. This
is a reading guide; levels and explicit `--tests` order determine execution.
The Category column retains the CLI registry category.

### System Validation

| Category | Check | Test content | Main command(s) | Target SKUs / conditions |
|---|---|---|---|---|
| onboarding | `software_versions` | Driver, firmware and installed software versions | `nvidia-smi --query-gpu=driver_version,vbios_version --format=csv,noheader`; configured `nvcc --version`; `ofed_info -s`; `dcgmi --version`; `ibv_devinfo --version`; `nvidia-fabricmanager --version` when required by the SKU | All |
| onboarding | `cpu_inventory` | SKU-configured CPU socket and logical-CPU inventory | `lscpu` | Any SKU with `bom.enabled: true`; otherwise SKIP |
| onboarding | `memory_inventory` | SKU-configured system-memory inventory | `free -b` | Any SKU with `bom.enabled: true`; otherwise SKIP |
| onboarding | `bom_nic_inventory` | SKU-configured RDMA, host and Smart NIC inventory and link-speed strings | `lspci -D` | Any SKU with `bom.enabled: true`; otherwise SKIP |
| onboarding | `local_nvme` | Local NVMe visibility, capacity, disk type and SMART media/controller error counters | `lsblk -d -o NAME,MODEL,SIZE,ROTA,TYPE`; `nvme list`; `nvme smart-log` | Any SKU with `bom.enabled: true`; otherwise SKIP |
| onboarding | `rack_capacity` | Maximum selected hosts for one configured rack | No external command | Any SKU with `bom.rack_max_hosts`; otherwise SKIP |
| onboarding | `oca_version` | Oracle Cloud Agent package version on each host; configurable minimum version | `cat /etc/os-release`; `rpm -q`, `dpkg-query`, and `snap list` for `oracle-cloud-agent` | All; Linux package installations; missing or uncomparable versions WARN |
| onboarding | `numa_topology` | CPU and memory NUMA topology | `numactl --hardware` | All |
| onboarding | `ssh_connectivity` | SSH access and launcher-to-peer connectivity | `hostname` over SSH; `ssh -o BatchMode=yes -o ConnectTimeout=10 -- <peer> hostname` from launcher | All; multi-host |

### GPU Validation

| Category | Check | Test content | Main command(s) | Target SKUs / conditions |
|---|---|---|---|---|
| onboarding | `nvidia_smi` | GPU inventory, driver, memory and ECC mode | `nvidia-smi --query-gpu=index,name,driver_version,memory.total,ecc.mode.current --format=csv,noheader,nounits`; `nvidia-smi --query-gpu=compute_cap --format=csv,noheader` | All |
| onboarding | `gpu_topology` | GPU and NIC topology inventory | `nvidia-smi topo -m` | All |
| onboarding | `numa_affinity` | GPU CPU/NUMA affinity reported by the driver | `nvidia-smi topo -m` CPU/NUMA affinity columns | All; warns when the driver does not expose affinity |
| onboarding | `pcie_link` | GPU PCIe link status and negotiated characteristics | `nvidia-smi -q` | All |
| onboarding | `nvlink` | GPU NVLink status | `nvidia-smi nvlink -s` | A100, H100, H200, B200, GB200 and GB300 with current `nvlink` flags; others SKIP |
| onboarding | `fabricmanager` | Fabric Manager service state | `systemctl is-active nvidia-fabricmanager` | A100, H100, H200, B200, GB200, B300, GB300; others SKIP |
| onboarding | `kernel_xid` | NVIDIA Xid events in the current boot log | `journalctl -k --no-pager -b` | All |
| onboarding | `ecc_remap` | ECC errors, retired pages and row remapping | `nvidia-smi -q -d ECC,REMAP,RETIRED_PAGES` | All |
| onboarding | `clocks_throttle` | GPU hardware slowdown, thermal and power-brake events | `nvidia-smi --query-gpu=index,clocks_event_reasons.active --format=csv,noheader` | All |
| diagnostics | `dcgmi` | DCGM diagnostic suite | `dcgmi diag -r <level> -j` | All |
| bandwidth | `babelstream` | GPU memory bandwidth workloads | `cuda-stream --device <gpu>` | All |
| bandwidth | `nvbandwidth` | Configured GPU memory and interconnect bandwidth workloads | `nvbandwidth -t <configured-test>`; optional `mpirun` for multi-node | All have test names; multi-node is GB300 only and requires at least two hosts. See build caveat below. |
| burn | `gpu_burn` | Sustained GPU compute stress and health monitoring with the configured backend | `gpu_burn -m <percent>% [-tc] [-d] <seconds>` | All |
| burn | `gpu_fryer` | Sustained GPU compute stress using Hugging Face gpu-fryer | `gpu-fryer [options] <seconds>` | All |

### Network Validation

| Category | Check | Test content | Main command(s) | Target SKUs / conditions |
|---|---|---|---|---|
| onboarding | `network_mode` | Detect or confirm the OCI RDMA network mode | `curl -fsSL --max-time <seconds> -H 'Authorization: Bearer Oracle' <IMDS-host-URL>` | All |
| ipv6 | `ipv6_config` | IPv6 global address, default route and interface configuration | `ip -j -6 address show`; `ip -j -6 route show default` | Extended levels; explicit IPv6 profile |
| ipv6 | `ipv6_dns` | Configured AAAA/DNS resolution | `getent ahostsv6 <name>` | Extended levels; optional configured names |
| ipv6 | `ipv6_connectivity` | Configured IPv6 path reachability | `ping -6` | Extended levels; optional configured paths |
| ipv6 | `ipv6_tcp_bandwidth` | IPv6 TCP throughput | `iperf3 -6` | Extended levels; optional two-host paths |
| ipv6 | `ipv6_oci` | Configured OCI HTTPS endpoint over IPv6 | `curl -6` | Extended levels; optional configured endpoints |
| diagnostics | `nic_inventory` | NIC carrier, negotiated speed and optional expected LLDP peer | `ethtool <interface>`; optional `lldpcli` | All; enable and configure interfaces; LLDP requires a host agent and switch advertisements |
| onboarding | `rdma_iface` | Active RDMA devices, netdevs and multiplanar VRF bindings | `rdma link`; `ip -j -d link show` in multiplanar mode | All; requires suitable RDMA devices |
| onboarding | `rdma_link` | Active RDMA devices and VRF bindings | Same as `rdma_iface` (compatibility alias) | All; requires suitable RDMA devices |
| diagnostics | `network_ping` | Configured local or cross-host IP paths and packet loss, optionally sampled | `ping` with configured source, family and optional VRF | All; enable and configure paths; ICMP and routing must be allowed |
| rdma | `gpudirect_rdma` | GPUDirect RDMA prerequisites | `lsmod`; `ib_write_bw --help` | All; requires GPUDirect RDMA prerequisites |
| diagnostics | `tcp_bandwidth` | Frontend or backend TCP throughput | `iperf3` client with source binding and optional VRF | All; enable and configure paths and running target servers |
| rdma | `rdma_bw` | Per-rail RDMA write bandwidth | `ib_write_bw [options] -d <device> [server-address]` | All; multi-host, suitable RDMA devices required |
| rdma | `rdma_lat` | Per-rail RDMA write latency | `ib_write_lat [options] -d <device> [server-address]` | All; multi-host, suitable RDMA devices required |
| rdma | `rdma_perf` | Per-rail RDMA write bandwidth and latency | `ib_write_bw [options] -d <device> [server-address]`; `ib_write_lat [options] -d <device> [server-address]` | All; multi-host, suitable RDMA devices required |
| rdma | `rdma_read` | Per-rail RDMA read bandwidth | `ib_read_bw [options] -d <device> [server-address]` | All; multi-host, suitable RDMA devices required |
| rdma | `rdma_send` | Per-rail RDMA send bandwidth | `ib_send_bw [options] -d <device> [server-address]` | All; multi-host, suitable RDMA devices required |
| rdma | `gdr_perf` | Per-rail RDMA write bandwidth using GPU memory | `ib_write_bw [options] --use_cuda -d <device> [server-address]` | All; multi-host, CUDA-enabled perftest and GPUDirect RDMA required |
| ipv6 | `ipv6_rdma_perf` | Per-rail RDMA bandwidth and latency using IPv6 addresses/GIDs | `ib_write_bw` and `ib_write_lat` with IPv6 options | Extended levels; explicit IPv6 profile; multi-host |

### Storage Validation

| Category | Check | Test content | Main command(s) | Target SKUs / conditions |
|---|---|---|---|---|
| diagnostics | `storage` | Filesystem capacity and striping; optional read-only I/O | `df -hT <path>`; `xfs_info <path>`; `lfs df -h <path>`; `lfs getstripe <path>`; optional read-only `fio` | All; disabled until configured |
| diagnostics | `lustre_client` | Lustre mount, capacity and stripe configuration | `findmnt`; `lfs df`; `lfs getstripe` | All; enable and configure a mounted Lustre path |
| diagnostics | `filesystem_perf` | Local NVMe, shared filesystem or Lustre read/write throughput and IOPS | `fio` on configured files or dedicated test directories | All; enable and configure jobs, paths and workload; write jobs need free space |
| diagnostics | `object_storage` | OCI Object Storage download throughput | `oci os object get`; `wc`; temporary-file cleanup | All; enable and configure bucket, existing object, scratch directory and read access |
| diagnostics | `object_upload` | OCI Object Storage upload throughput and temporary object cleanup | `oci os object put`; `oci os object delete` | All; enable and configure source file, bucket, dedicated prefix, create/delete access and supported OCI CLI |

### Distributed GPU Validation

| Category | Check | Test content | Main command(s) | Target SKUs / conditions |
|---|---|---|---|---|
| nccl | `nccl_single_alltoall` | One-host GPU-to-GPU all-to-all: GPUs exchange data directly; no MPI | `alltoall_perf -b 8 -e 8G -f 2 -g <gpu-count>` | All GPUs on the local host |
| nccl | `nccl_single_allreduce` | One-host GPU-to-GPU all-reduce: GPUs reduce values and share the result; no MPI | `all_reduce_perf -b 8 -e 8G -f 2 -g <gpu-count>` | All GPUs on the local host |
| onboarding | `placement` | GPU memory fabric and deployment-group placement | IMDS `curl` as in `network_mode`; select hosts from returned or configured inventory | All; multi-host |
| onboarding | `imex` | IMEX service and configured multi-host membership | `cat /etc/nvidia-imex/nodes_config.cfg`; `systemctl is-active nvidia-imex`; IMDS `curl` | GB200, GB300; multi-host |
| nccl | `nccl_multi_allreduce` | Cross-host MPI all-reduce: one rank per GPU reduces values and shares the result | `mpirun [host, rank and environment options] all_reduce_perf -b 1G -e 16G -f 2 -g 1 -n 50` | Selected hosts; one MPI rank per GPU |
| nccl | `nccl_multi_alltoall` | Cross-host MPI all-to-all: one rank per GPU exchanges data with every other rank | `mpirun [host, rank and environment options] alltoall_perf -b 1G -e 16G -f 2 -g 1 -n 50` | Selected hosts; one MPI rank per GPU |
| ipv6 | `ipv6_nccl_multi_allreduce`, `ipv6_nccl_multi_alltoall` | Cross-host NCCL collectives with IPv6 bootstrap/socket settings | Same nccl-tests commands with IPv6 profile environment | Extended levels; explicit IPv6 profile; multi-host |

`nvbandwidth.cuda_arch` currently lists only A10, B300 and GB300; the other
SKUs need an architecture entry in `config/` before this check can run,
even with a preinstalled binary. GB300 has `nvlink: true` configured and is
checked with `nvidia-smi nvlink -s`; B300 remains skipped until its deployment
specific NVLink behavior is verified.
For multiplanar RDMA, the perftest commands are prefixed with configured
`ip vrf exec <vrf> numactl -N <node>` and use the configured IPv6/GID options.

`oca_version` checks Oracle Cloud Agent on each selected host. It reads that
host's `/etc/os-release`, prefers `dpkg-query` and snap on Debian/Ubuntu and
`rpm` on Oracle Linux/RHEL-family systems, and also probes the other package
managers to cover alternative installations. It records all detected package
versions and the raw output. It is enabled in all levels; set
`oca_version.enabled: false` to disable it. The configured minimum version is
`1.64.0`; set `oca_version.min_version` to another quoted numeric version if
needed. Without a minimum, or if no package is detected, the check reports WARN. Comparison
uses the numeric version core and accepts an optional numeric package release;
epochs, prereleases and other suffixes are reported as uncomparable (WARN), not
assumed compliant. This checks package versions, not agent service or plugin
health. TODO(verify): confirm package names and query output on the OCI images in
use; custom or non-package installations may need additional detection.
