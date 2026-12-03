# 级别说明

级别由“环境前缀 + 验证深度”组成。`extended` 在 `basic` 基础上累加检查；`custom_image_*` 先执行镜像和工具门禁，再执行对应的 Ubuntu 检查。

| 级别 | 包含内容 | 用途 |
|---|---|---|
| `ubuntu_basic` | 完整基础矩阵：拓扑、板载健康、RDMA/NCCL、GPU 与内存、DCGM r2，以及低成本健康检查 | Ubuntu 镜像基线验证 |
| `ubuntu_extended` | 在 `ubuntu_basic` 上增加 RDMA read/send、20 分钟 `gpu_burn`、IP/TCP/网卡、错缆和链路抖动检查；DCGM r3 | 更深入的 fabric 和主机验证 |
| `custom_image_basic` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_basic` | 客户镜像门禁和基线验证 |
| `custom_image_extended` | `image_inventory`、`tool_inventory` 镜像门禁，加 `ubuntu_extended` | 客户镜像门禁和扩展验证 |

`basic` 是 `ubuntu_basic` 的别名，`extended` 是 `ubuntu_extended` 的别名。旧的 `standard` 仅为兼容保留，新命令不要再使用。

A10 使用 `a10_basic`、`a10_extended`、`a10_custom_image_basic` 和 `a10_custom_image_extended`。支持的 A10 部署没有 RDMA fabric，因此这些级别省略 RDMA 和多机检查。存储、Lustre、对象存储和站点网络检查仍需按需启用。

级别矩阵和参数维护在 `config/base.yaml`；设计来源为 `gputest_levels.xlsx`。
