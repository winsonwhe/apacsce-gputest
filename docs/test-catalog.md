# Test catalog

Use `python3 -m gputest.cli list` for the live registry. The UI **Test catalog** groups these checks by the same categories.

| Category | Checks | Default levels |
|---|---|---|
| Environment and topology | `network_mode`, `placement` | All Ubuntu and custom-image levels |
| Board checks | `nvidia_smi`, `software_versions`, `oca_version`, `numa_topology`, `numa_affinity`, `rdma_iface`, `rdma_link`, `gpu_topology`, `fabricmanager`, `imex`, `ssh_connectivity` | All Ubuntu and custom-image levels |
| RDMA performance | `rdma_bw`, `gpudirect_rdma`, `gdr_perf`, `rdma_lat`, `rdma_read`, `rdma_send` | `rdma_read`/`rdma_send` are extended only |
| NCCL | `nccl_local_allreduce`, `nccl_local_alltoall`, `nccl_allreduce`, `nccl_alltoall` | All Ubuntu and custom-image levels |
| GPU and memory | `gpu_fryer`, `nvbandwidth`, `babelstream`, `dcgmi`, `gpu_burn` | `gpu_burn` is extended only |
| Additional health | `kernel_xid`, `ecc_remap`, `pcie_link`, `nvlink`, `clocks_throttle` | All Ubuntu and custom-image levels |
| Network | `network_ping`, `tcp_bandwidth`, `nic_inventory`, `mis_cabling`, `link_flapping` | Extended only |
| Image gate | `image_inventory`, `tool_inventory` | Custom-image levels only |
| Optional diagnostics | `storage`, `lustre_client`, `filesystem_perf`, `object_storage`, `object_upload` | Explicit `--tests` selection |

Checks may return `SKIP` when a tool, capability, host count or site configuration is unavailable.
