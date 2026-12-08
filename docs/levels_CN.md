# 级别说明

级别由“环境前缀 + 验证深度”组成。`extended` 在 `basic` 基础上累加检查；`custom_image_*` 先执行镜像和工具门禁，再执行对应的 Ubuntu 检查。

| 级别 | 包含内容 | 用途 |
|---|---|---|
| `ubuntu_basic` | 与 GB300 多平面和单平面交付手册对齐的 onboarding 检查：拓扑、GPU、NUMA、RDMA、NCCL、本地 NVMe、GPU 带宽、压力和 DCGM | 手册对齐的主机交付验证 |
| `ubuntu_extended` | 在 `ubuntu_basic` 上增加项目专用 BOM、服务、内核、PCIe、NVLink、时钟、SSH、RDMA read/send、burn、网络诊断和 IPv6 验证 | 更深入的主机和 fabric 验证 |
| `custom_image_basic` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_basic` | 客户镜像门禁和基线验证 |
| `custom_image_extended` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_extended` | 客户镜像门禁和扩展验证 |

`basic` 是 `ubuntu_basic` 的别名，`extended` 是 `ubuntu_extended` 的别名。旧的 `standard` 仅为兼容保留，新命令不要再使用。

NCCL 测试名称为 `nccl_single_allreduce`、`nccl_single_alltoall`、
`nccl_multi_allreduce` 和 `nccl_multi_alltoall`。IPv6 测试只加入 extended
等级，包括 `ipv6_config`、`ipv6_dns`、`ipv6_connectivity`、`ipv6_oci`、
`ipv6_tcp_bandwidth`、`ipv6_rdma_perf`、`ipv6_nccl_multi_allreduce` 和
`ipv6_nccl_multi_alltoall`。

当前配置的完整测试项为：

- `ubuntu_basic` / `basic`（23 项）：`network_mode`、`placement`、`nvidia_smi`、`software_versions`、`numa_topology`、`numa_affinity`、`rdma_iface`、`rdma_link`、`gpu_topology`、`imex`、`local_nvme`、`rdma_bw`、`gpudirect_rdma`、`gdr_perf`、`rdma_lat`、`nccl_single_allreduce`、`nccl_single_alltoall`、`nccl_multi_allreduce`、`nccl_multi_alltoall`、`gpu_fryer`、`nvbandwidth`、`babelstream`、`dcgmi`。
- `ubuntu_extended` / `extended`（51 项）：包含全部 basic 测试，并增加 `cpu_inventory`、`memory_inventory`、`bom_nic_inventory`、`rack_capacity`、`oca_version`、`fabricmanager`、`ssh_connectivity`、`kernel_xid`、`ecc_remap`、`pcie_link`、`nvlink`、`clocks_throttle`、`rdma_read`、`rdma_send`、`gpu_burn`、`network_ping`、`tcp_bandwidth`、`nic_inventory`、`mis_cabling`、`link_flapping`、`ipv6_config`、`ipv6_dns`、`ipv6_connectivity`、`ipv6_oci`、`ipv6_tcp_bandwidth`、`ipv6_rdma_perf`、`ipv6_nccl_multi_allreduce` 和 `ipv6_nccl_multi_alltoall`。
- `custom_image_basic`（25 项）：`image_inventory`、`tool_inventory` 加全部 basic 测试。
- `custom_image_extended`（53 项）：`image_inventory`、`tool_inventory` 加全部 extended 测试。

A10 使用 `a10_basic`、`a10_extended`、`a10_custom_image_basic` 和 `a10_custom_image_extended`。支持的 A10 部署没有 RDMA fabric，因此这些级别省略 RDMA 和多机检查。存储、Lustre、对象存储和站点网络检查仍需按需启用。

级别矩阵和参数维护在 `config/base.yaml`；设计来源为 `gputest_levels.xlsx`。
