# 级别说明

级别由“环境前缀 + 验证深度”组成。`extended` 在 `basic` 基础上累加检查；`custom_image_*` 先执行镜像和工具门禁，再执行对应的 Ubuntu 检查。

| 级别 | 包含内容 | 用途 |
|---|---|---|
| `ubuntu_basic` | 与 GB300 多平面和单平面交付手册对齐的 onboarding 检查：拓扑、GPU、NUMA、RDMA、NCCL、本地 NVMe、GPU 带宽、压力和 DCGM | 手册对齐的主机交付验证 |
| `ubuntu_extended` | 在 `ubuntu_basic` 上增加项目专用 BOM、服务、内核、PCIe、NVLink、时钟、SSH、RDMA read/send、burn 和网络诊断 | 更深入的主机和 fabric 验证 |
| `custom_image_basic` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_basic` | 客户镜像门禁和基线验证 |
| `custom_image_extended` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_extended` | 客户镜像门禁和扩展验证 |

`basic` 是 `ubuntu_basic` 的别名，`extended` 是 `ubuntu_extended` 的别名。旧的 `standard` 仅为兼容保留，新命令不要再使用。

A10 使用 `a10_basic`、`a10_extended`、`a10_custom_image_basic` 和 `a10_custom_image_extended`。支持的 A10 部署没有 RDMA fabric，因此这些级别省略 RDMA 和多机检查。存储、Lustre、对象存储和站点网络检查仍需按需启用。

级别矩阵和参数维护在 `config/base.yaml`；设计来源为 `gputest_levels.xlsx`。
