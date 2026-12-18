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
python3 -m gputest.cli run --sku a10 --level basic --mock

# 只预览扩展矩阵，不执行负载或 SSH
python3 -m gputest.cli run --sku gb300 --level extended --dry-run

# 在ubuntu标准镜像实际运行
python3 -m gputest.cli run --sku gb300 --level extended --nodes host1,host2

# 验证客户镜像
python3 -m gputest.cli run --sku gb300 --level custom_image_extended --nodes host1,host2
```

详见[运行说明](docs/running-tests_CN.md)。

## IP 地址族

默认 IPv4，使用 `--ip-family ipv6` 选择 IPv6。例如：

```bash
python3 -m gputest.cli run --sku gb300 --level extended --ip-family ipv6 --nodes host1,host2
python3 -m gputest.cli run --sku gb300 --tests network_ping,tcp_bandwidth --ip-family ipv4 --dry-run
```

在 `ipv4` 或 `ipv6` 中配置 OCI 端点；启用 `network_ping.paths` 和 `tcp_bandwidth.paths`，并为每条路径指定 `family: ipv4` 或 `ipv6`。TCP 目标需要运行 iperf3 服务。RDMA 和 NCCL 需要多台主机及对应地址族的网络配置；IPv6 使用 `rdma_perf.ipv6` 和 `nccl.ipv6`。可选项未配置时为 SKIP，性能阈值未设置时可能为 WARN。OCI 多平面网络不一定支持 IPv4，选择前需确认实际网络。

## 级别

| 级别 | 用途 |
|---|---|
| `basic/ubuntu_basic` | 完整 Ubuntu 基线矩阵，包括拓扑、板载健康、RDMA/NCCL、GPU 与内存、DCGM r2 和低成本健康检查。 |
| `extended/ubuntu_extended` | 在 `basic` 上增加项目专用 BOM、服务、内核、PCIe、NVLink、时钟、SSH、RDMA read/send、burn、网络和 IPv6 诊断。 |
| `custom_image_basic` | 先执行 `image_inventory`、`tool_inventory` 镜像门禁，再执行 `basic`。 |
| `custom_image_extended` | 先执行 `image_inventory`、`tool_inventory` 镜像门禁，再执行 `extended`。 |

`basic` 和 `extended` 仍分别是 `ubuntu_basic`、`ubuntu_extended` 的别名。详见[级别说明](docs/levels_CN.md)。

## 测试目录

控制器和 UI 使用同一份注册表。UI 的 **Test catalog** 页面按类别分组，并显示每个检查配置在哪些级别和 SKU 中。

| 类别 | 检查 |
|---|---|
| 环境与平台 | `network_mode`、`cpu_inventory`、`memory_inventory`、`bom_nic_inventory`、`local_storage`、`local_nvme`、`rack_capacity`、`bom_inventory`、`numa_topology`、`numa_affinity`、`software_versions`、`oca_version`、`ssh_connectivity` |
| GPU 健康与诊断 | `nvidia_smi`、`gpu_topology`、`fabricmanager`、`kernel_xid`、`ecc_remap`、`pcie_link`、`nvlink`、`clocks_throttle`、`dcgmi` |
| 网络与 Fabric | `rdma_iface`、`rdma_link`、`nic_inventory`、`mis_cabling`、`link_flapping`、`network_config(v4 or v6)`、`network_oci(v4 or v6)`、`network_ping(v4 or v6)`、`tcp_bandwidth(v4 or v6)` |
| RDMA 性能 | `gpudirect_rdma`、`rdma_perf(v4 or v6)`、`rdma_bw(v4 or v6)`、`rdma_lat(v4 or v6)`、`rdma_read(v4 or v6)`、`rdma_send(v4 or v6)`、`gdr_perf(v4 or v6)` |
| GPU 性能与压力 | `gpu_burn`、`gpu_fryer`、`nvbandwidth`、`babelstream` |
| 分布式 GPU 通信 | `nccl_single_allreduce`、`nccl_single_alltoall`、`nccl_multi_allreduce(v4 or v6)`、`nccl_multi_alltoall(v4 or v6)`、`imex` |
| 存储与数据服务 | `storage`、`lustre_client`、`filesystem_perf`、`object_storage`、`object_upload` |
| 镜像门禁 | `image_inventory`、`tool_inventory` |
| 镜像门禁 | `image_inventory`、`tool_inventory` |
| 可选诊断 | `storage`、`lustre_client`、`filesystem_perf`、`object_storage`、`object_upload` |

存储、Lustre、对象存储和其他站点专用检查默认按需选择。详见[完整测试目录](docs/test-catalog_CN.md)。


