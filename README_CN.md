# GPUTEST：GPU 验证工具包

[English](README.md) · [详细中文文档](docs/advanced-guide_CN.md)

使用预检、压力、带宽、DCGM、RDMA 和 NCCL 检查验证 NVIDIA GPU 主机。要求 Python 3.10+ 和 PyYAML；模拟模式无需 GPU。

## 安装

```bash
git clone https://github.com/winsonwhe/apacsce-gputest.git
cd apacsce-gputest
./install.sh
```

无 GPU 的跳板机可使用 `./install.sh --control-plane`，让 GPU 工具在远程清单节点构建。详见[安装说明](docs/installation_CN.md)。

## 快速开始

```bash
# 查看注册检查及其分类
python3 -m gputest.cli list

# 无 GPU，运行 Ubuntu 基线矩阵
python3 -m gputest.cli run --sku a10 --level ubuntu_basic --mock

# 只预览扩展矩阵，不执行负载或 SSH
python3 -m gputest.cli run --sku gb300 --level ubuntu_extended --dry-run

# 在ubuntu标准镜像实际运行
python3 -m gputest.cli run --sku gb300 --level ubuntu_extended --nodes host1,host2

# 验证客户镜像
python3 -m gputest.cli run --sku gb300 --level custom_image_extended --nodes host1,host2
```

详见[运行说明](docs/running-tests_CN.md)。

## IPv6 测试

IPv6 检查归入 extended 等级。使用 `--ip-family ipv6` 可以选择专用的
IPv6 测试配置；该模式会读取 `config/base.yaml` 中的 IPv6 检查组合，而
不是默认的 IPv4 测试组合：

```bash
# 单机 IPv6 地址和连通性检查
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6

# 多机 IPv6 RDMA 和 NCCL 检查
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 \
  --nodes host1,host2

# 只预览 IPv6 命令
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 \
  --nodes host1,host2 --dry-run
```

运行真实硬件测试前，请在 `config/base.yaml` 中配置 IPv6 输入：
`ipv6.dns_names` 用于 AAAA 解析，`ipv6.connectivity_paths` 用于 ping 路径，
`ipv6.tcp_paths` 用于 IPv6 iperf3，`ipv6.oci_endpoints` 用于 OCI HTTPS
探测。IPv6 RDMA 和 NCCL 分别使用 `rdma_perf.ipv6` 与 `nccl.ipv6` 配置。
IPv6 RDMA 和 NCCL 检查至少需要两台主机；未配置的端点或阈值会根据具体
检查报告 SKIP 或 WARN。

## 级别

| 级别 | 用途 |
|---|---|
| `ubuntu_basic` | 完整 Ubuntu 基线矩阵，包括拓扑、板载健康、RDMA/NCCL、GPU 与内存、DCGM r2 和低成本健康检查。 |
| `ubuntu_extended` | 在 `ubuntu_basic` 上增加项目专用 BOM、服务、内核、PCIe、NVLink、时钟、SSH、RDMA read/send、burn、网络和 IPv6 诊断。 |
| `custom_image_basic` | 先执行 `image_inventory`、`tool_inventory` 镜像门禁，再执行 `ubuntu_basic`。 |
| `custom_image_extended` | 先执行 `image_inventory`、`tool_inventory` 镜像门禁，再执行 `ubuntu_extended`。 |

`basic` 和 `extended` 仍分别是 `ubuntu_basic`、`ubuntu_extended` 的别名。旧的 `standard` 只作为兼容别名保留。A10 使用对应的 `a10_*` 级别，不包含 RDMA 和多机检查。详见[级别说明](docs/levels_CN.md)。

## 测试目录

控制器和 UI 使用同一份注册表。UI 的 **Test catalog** 页面按类别分组，并显示每个检查配置在哪些级别和 SKU 中。

| 类别 | 检查 |
|---|---|
| 环境与拓扑 | `network_mode` |
| 板载检查 | `nvidia_smi`、`software_versions`、`oca_version`、`numa_topology`、`numa_affinity`、`rdma_iface`、`rdma_link`、`gpu_topology`、`fabricmanager`、`imex`、`ssh_connectivity` |
| RDMA 性能 | `rdma_bw`、`gpudirect_rdma`、`gdr_perf`、`rdma_lat`、`rdma_read`、`rdma_send` |
| NCCL | `nccl_single_allreduce`、`nccl_single_alltoall`、`nccl_multi_allreduce`、`nccl_multi_alltoall` |
| IPv6 | `ipv6_config`、`ipv6_dns`、`ipv6_connectivity`、`ipv6_oci`、`ipv6_tcp_bandwidth`、`ipv6_rdma_perf`、`ipv6_nccl_multi_allreduce`、`ipv6_nccl_multi_alltoall` |
| GPU 与内存 | `gpu_fryer`、`nvbandwidth`、`babelstream`、`dcgmi`、`gpu_burn` |
| 附加健康检查 | `kernel_xid`、`ecc_remap`、`pcie_link`、`nvlink`、`clocks_throttle` |
| 网络 | `network_ping`、`tcp_bandwidth`、`nic_inventory`、`mis_cabling`、`link_flapping` |
| 镜像门禁 | `image_inventory`、`tool_inventory` |
| 可选诊断 | `storage`、`lustre_client`、`filesystem_perf`、`object_storage`、`object_upload` |

存储、Lustre、对象存储和其他站点专用检查默认按需选择。详见[完整测试目录](docs/test-catalog_CN.md)。


