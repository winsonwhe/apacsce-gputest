# Levels

Levels use an environment prefix and a validation depth. `extended` adds checks to `basic`; the custom-image levels add image and tool gates before running the same Ubuntu checks.

| Level | Checks included | Use |
|---|---|---|
| `ubuntu_basic` | The onboarding checks documented by the GB300 multiplanar and single-plane handover manuals: topology, GPU, NUMA, RDMA, NCCL, local NVMe, GPU bandwidth, stress and DCGM checks | Manual-aligned host handover validation |
| `ubuntu_extended` | `ubuntu_basic` plus project-specific BOM, service, kernel, PCIe, NVLink, clock, SSH, RDMA read/send, burn, network diagnostics and IPv6 validation | Deeper host and fabric validation |
| `custom_image_basic` | `image_inventory` and `tool_inventory`, then `ubuntu_basic` | Gate and baseline validation for a customer image |
| `custom_image_extended` | `image_inventory` and `tool_inventory`, then `ubuntu_extended` | Gate and extended validation for a customer image |

`basic` is an alias for `ubuntu_basic`; `extended` is an alias for `ubuntu_extended`. The former `standard` name remains only as a compatibility alias and should not be used in new commands.

The NCCL checks are named `nccl_single_allreduce`, `nccl_single_alltoall`,
`nccl_multi_allreduce` and `nccl_multi_alltoall`. The IPv6 checks are included
only in the extended levels: `ipv6_config`, `ipv6_dns`, `ipv6_connectivity`,
`ipv6_oci`, `ipv6_tcp_bandwidth`, `ipv6_rdma_perf`,
`ipv6_nccl_multi_allreduce` and `ipv6_nccl_multi_alltoall`.

The exact configured checks are:

- `ubuntu_basic` / `basic` (23): `network_mode`, `placement`, `nvidia_smi`, `software_versions`, `numa_topology`, `numa_affinity`, `rdma_iface`, `rdma_link`, `gpu_topology`, `imex`, `local_nvme`, `rdma_bw`, `gpudirect_rdma`, `gdr_perf`, `rdma_lat`, `nccl_single_allreduce`, `nccl_single_alltoall`, `nccl_multi_allreduce`, `nccl_multi_alltoall`, `gpu_fryer`, `nvbandwidth`, `babelstream`, `dcgmi`.
- `ubuntu_extended` / `extended` (51): all `basic` checks plus `cpu_inventory`, `memory_inventory`, `bom_nic_inventory`, `rack_capacity`, `oca_version`, `fabricmanager`, `ssh_connectivity`, `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle`, `rdma_read`, `rdma_send`, `gpu_burn`, `network_ping`, `tcp_bandwidth`, `nic_inventory`, `mis_cabling`, `link_flapping`, `ipv6_config`, `ipv6_dns`, `ipv6_connectivity`, `ipv6_oci`, `ipv6_tcp_bandwidth`, `ipv6_rdma_perf`, `ipv6_nccl_multi_allreduce`, and `ipv6_nccl_multi_alltoall`.
- `custom_image_basic` (25): `image_inventory`, `tool_inventory`, plus all `basic` checks.
- `custom_image_extended` (53): `image_inventory`, `tool_inventory`, plus all `extended` checks.

A10 uses `a10_basic`, `a10_extended`, `a10_custom_image_basic` and `a10_custom_image_extended`. These omit RDMA and multi-host checks because the supported A10 deployment has no RDMA fabric. Storage, Lustre, object storage and optional site-network checks remain opt-in.

The level matrix and parameters are maintained in `config/base.yaml`; the source design is `gputest_levels.xlsx`.
