# 测试目录

使用 `python3 -m gputest.cli list` 查看实时注册表。UI 的 **Test catalog** 页面也按相同类别分组展示。

| 类别 | 检查 | 默认级别 |
|---|---|---|
| 环境与拓扑 | `network_mode`、`placement` | 所有 Ubuntu 和客户镜像级别 |
| 板载检查 | `nvidia_smi`、`software_versions`、`oca_version`、`numa_topology`、`numa_affinity`、`rdma_iface`、`rdma_link`、`gpu_topology`、`fabricmanager`、`imex`、`ssh_connectivity` | 所有 Ubuntu 和客户镜像级别 |
| RDMA 性能 | `rdma_bw`、`gpudirect_rdma`、`gdr_perf`、`rdma_lat`、`rdma_read`、`rdma_send` | `rdma_read`/`rdma_send` 仅 extended |
| NCCL | `nccl_local_allreduce`、`nccl_local_alltoall`、`nccl_allreduce`、`nccl_alltoall` | 所有 Ubuntu 和客户镜像级别 |
| GPU 与内存 | `gpu_fryer`、`nvbandwidth`、`babelstream`、`dcgmi`、`gpu_burn` | `gpu_burn` 仅 extended |
| 附加健康检查 | `kernel_xid`、`ecc_remap`、`pcie_link`、`nvlink`、`clocks_throttle` | 所有 Ubuntu 和客户镜像级别 |
| 网络 | `network_ping`、`tcp_bandwidth`、`nic_inventory`、`mis_cabling`、`link_flapping` | 仅 extended |
| 镜像门禁 | `image_inventory`、`tool_inventory` | 仅客户镜像级别 |
| 可选诊断 | `storage`、`lustre_client`、`filesystem_perf`、`object_storage`、`object_upload` | 使用 `--tests` 显式选择 |

当工具、能力、主机数量或站点配置不可用时，检查可以返回 `SKIP`。
