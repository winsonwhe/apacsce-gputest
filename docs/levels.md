# Levels

Levels use an environment prefix and a validation depth. `extended` adds checks to `basic`; the custom-image levels add image and tool gates before running the same Ubuntu checks.

| Level | Checks included | Use |
|---|---|---|
| `ubuntu_basic` | The onboarding checks documented by the GB300 multiplanar and single-plane handover manuals: topology, GPU, NUMA, RDMA, NCCL (single-node or single-rack multi-compute-tray), local storage, GPU bandwidth, stress and DCGM checks | Manual-aligned host handover validation |
| `ubuntu_extended` | `ubuntu_basic` plus project-specific BOM, service, kernel, PCIe, NVLink, clock, SSH, RDMA read/send, burn, network diagnostics, IPv6 validation, NCCL (multi-node or multi-rack) | Deeper host and fabric validation |
| `custom_image_basic` | `image_inventory` and `tool_inventory`, then `ubuntu_basic` | Gate and baseline validation for a customer image |
| `custom_image_extended` | `image_inventory` and `tool_inventory`, then `ubuntu_extended` | Gate and extended validation for a customer image |

`basic` is an alias for `ubuntu_basic`; `extended` is an alias for `ubuntu_extended`. 

Network checks use the same names for both families: `network_config(v4 or v6)`, `network_dns(v4 or v6)`, `network_oci(v4 or v6)`, `network_ping(v4 or v6)`, `tcp_bandwidth(v4 or v6)`, `rdma_bw(v4 or v6)`, `rdma_lat(v4 or v6)`, `nccl_multi_allreduce(v4 or v6)` and `nccl_multi_alltoall(v4 or v6)`. Select with `--ip-family`; IPv4 is the default.

The exact configured checks are:

- `ubuntu_basic` / `basic` (22): `network_mode`, `nvidia_smi`, `software_versions`, `numa_topology`, `numa_affinity`, `rdma_iface`, `rdma_link`, `gpu_topology`, `imex`, `local_storage`, `rdma_bw`, `gpudirect_rdma`, `gdr_perf`, `rdma_lat`, `nccl_single_allreduce(single node)`, `nccl_single_alltoall(single node)`, `nccl_multi_allreduce(single rack, mutli-compute-tray)`, `nccl_multi_alltoall(single rack, mutli-compute-tray)`, `gpu_fryer`, `nvbandwidth`, `babelstream`, `dcgmi`.
- `ubuntu_extended` / `extended` (45): all `basic` checks plus `cpu_inventory`, `memory_inventory`, `bom_nic_inventory`, `rack_capacity`, `oca_version`, `fabricmanager`, `ssh_connectivity`, `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle`, `rdma_read`, `rdma_send`, `gpu_burn`, `network_ping`, `tcp_bandwidth`, `nic_inventory`, `mis_cabling`, `link_flapping`, `network_config`, `network_dns`, `network_oci`, `nccl_multi_allreduce(multi-node or multi rack, mutli-compute-tray)`, `(multi-node or multi rack, mutli-compute-tray)`.
- `custom_image_basic` (24): `image_inventory`, `tool_inventory`, plus all `basic` checks.
- `custom_image_extended` (47): `image_inventory`, `tool_inventory`, plus all `extended` checks.

A10 uses `a10_basic`, `a10_extended`, `a10_custom_image_basic` and `a10_custom_image_extended`. These omit RDMA and multi-host checks because the supported A10 deployment has no RDMA fabric. Storage, Lustre, object storage and optional site-network checks remain opt-in.

The level matrix and parameters are maintained in `config/base.yaml`; the source design is `gputest_levels.xlsx`.
