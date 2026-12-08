# 测试目录

下表中的“全部”指配置的 A10、A100、H100、H200、L40S、B200、GB200、B300 和 GB300。命令、参数和阈值来自 `config/`，发现和遥测过程还可能执行其他命令。配置了某个 SKU 并不保证其工具、硬件能力或经过校准的阈值可用。

使用 `python3 -m gputest.cli run --sku <sku> --tests <check>` 运行单项检查；多主机检查加上 `--nodes n1,n2`，使用 `--dry-run` 预览。运行 `python3 -m gputest.cli list` 查看当前注册列表。下表按用途组织，实际执行顺序由配置组合或 `--tests` 决定；类别保留 CLI 中的名称。
burn 有两个独立的测试名称：`--tests gpu_burn` 使用 `gpu_burn.backend` 配置的后端
（默认是 `gpu-burn`），`--tests gpu_fryer` 会直接选择 Hugging Face 的 `gpu-fryer`。
单独选择这两个测试之一且未指定 `--level` 时，默认使用 `basic`（默认配置下为 2 分钟）；显式指定的 `--level` 优先，其他测试选择仍默认为 `extended`。

### 系统验证

| 类别 | 检查 | 内容与主要命令 | 条件 |
|---|---|---|---|
| onboarding | `software_versions` | 驱动、固件和软件版本；`nvidia-smi`、配置的 `nvcc`、`ofed_info`、`dcgmi`、`ibv_devinfo`；仅在机型要求时检查 `nvidia-fabricmanager` | 全部 |
| onboarding | `cpu_inventory` | 按 SKU 配置校验 CPU 插槽和逻辑 CPU 数量；命令：`lscpu` | 设置 `bom.enabled: true` 后启用 |
| onboarding | `memory_inventory` | 按 SKU 配置校验系统内存；命令：`free -b` | 设置 `bom.enabled: true` 后启用 |
| onboarding | `bom_nic_inventory` | 按 SKU 配置校验 RDMA、主机和 Smart NIC 的数量及速率；命令：`lspci -D` | 设置 `bom.enabled: true` 后启用 |
| onboarding | `local_nvme` | 校验本地 NVMe 设备、容量、磁盘类型及 SMART 媒体/控制器错误；命令：`lsblk`、`nvme list`、`nvme smart-log` | 设置 `bom.enabled: true` 后启用 |
| onboarding | `rack_capacity` | 校验单个机架的主机数量上限 | 配置 `bom.rack_max_hosts` 后启用 |
| onboarding | `oca_version` | Oracle Cloud Agent 软件包版本；检查 `/etc/os-release` 和软件包管理器 | 全部；未发现或无法比较的版本为 WARN |
| onboarding | `numa_topology` | CPU 和内存 NUMA 拓扑；`numactl --hardware` | 全部 |
| onboarding | `ssh_connectivity` | SSH 访问和启动端到其他主机的连接 | 全部；多主机 |

### GPU 验证

| 类别 | 检查 | 内容与主要命令 | 条件 |
|---|---|---|---|
| onboarding | `nvidia_smi` | GPU、驱动、显存、ECC 模式和计算能力；`nvidia-smi --query-gpu` | 全部 |
| onboarding | `gpu_topology` | GPU 和 NIC 拓扑；`nvidia-smi topo -m` | 全部 |
| onboarding | `numa_affinity` | 驱动报告的 GPU CPU/NUMA 亲和性；`nvidia-smi topo -m` | 全部；未提供时 WARN |
| onboarding | `pcie_link` | GPU PCIe 链路状态和协商参数；`nvidia-smi -q` | 全部 |
| onboarding | `nvlink` | NVLink 状态；`nvidia-smi nvlink -s` | 当前配置支持 A100、H100、H200、B200、GB200、GB300；其他 SKIP |
| onboarding | `fabricmanager` | Fabric Manager 服务状态；`systemctl is-active nvidia-fabricmanager` | A100、H100、H200、B200、GB200、B300、GB300；其他 SKIP |
| onboarding | `kernel_xid` | 本次启动的内核日志中的 NVIDIA Xid；`journalctl -k --no-pager -b` | 全部 |
| onboarding | `ecc_remap` | ECC 错误、退役页面和行重映射；`nvidia-smi -q -d ECC,REMAP,RETIRED_PAGES` | 全部 |
| onboarding | `clocks_throttle` | GPU 硬件降速、温度和电源制动事件；查询 `clocks_event_reasons.active` | 全部 |
| diagnostics | `dcgmi` | DCGM 诊断；`dcgmi diag -r <level> -j` | 全部 |
| bandwidth | `babelstream` | GPU 内存带宽；`cuda-stream --device <gpu>` | 全部 |
| bandwidth | `nvbandwidth` | 配置的 GPU 内存和互连带宽；`nvbandwidth -t <configured-test>` | 多节点仅 GB300 且至少两台主机；见下方构建限制 |
| burn | `gpu_burn` | 使用配置后端执行持续计算压力和健康监控 | `gpu_burn -m <percent>% [-tc] [-d] <seconds>` | 全部 |
| burn | `gpu_fryer` | 使用 Hugging Face gpu-fryer 执行持续计算压力和健康监控 | `gpu-fryer [options] <seconds>` | 全部 |

### 网络验证

| 类别 | 检查 | 内容与主要命令 | 条件 |
|---|---|---|---|
| onboarding | `network_mode` | 通过 IMDS 检测或确认 OCI RDMA 网络模式 | 全部 |
| diagnostics | `nic_inventory` | 网卡载波、协商速率及可选 LLDP 对端；`ethtool`、`lldpcli` | 需启用并配置接口；LLDP 需要主机代理和交换机通告 |
| onboarding | `rdma_iface`、`rdma_link` | 活动 RDMA 设备、网络接口和多平面 VRF 绑定；`rdma link`、`ip -j -d link show`；后者为兼容别名 | 需合适的 RDMA 设备 |
| diagnostics | `network_ping` | 配置的本地或跨主机 IP 路径和丢包，可选采样；`ping` | 需配置路径并允许 ICMP 和路由 |
| rdma | `gpudirect_rdma` | GPUDirect RDMA 前提条件；`lsmod`、`ib_write_bw --help` | 需满足 GPUDirect RDMA 前提条件 |
| diagnostics | `tcp_bandwidth` | 前端或后端 TCP 吞吐；`iperf3` | 需配置路径并启动目标服务器 |
| rdma | `rdma_bw`、`rdma_lat`、`rdma_perf` | 各 rail 的写入带宽、延迟或两者；`ib_write_bw`、`ib_write_lat` | 多主机，需合适的 RDMA 设备 |
| rdma | `rdma_read`、`rdma_send` | 各 rail 的读取或发送带宽；`ib_read_bw`、`ib_send_bw` | 多主机，需合适的 RDMA 设备 |
| rdma | `gdr_perf` | 使用 GPU 内存的各 rail RDMA 写入带宽；`ib_write_bw --use_cuda` | 多主机，需支持 CUDA 的 perftest 和 GPUDirect RDMA |

| ipv6 | `ipv6_config`、`ipv6_dns`、`ipv6_connectivity` | IPv6 地址、默认路由、AAAA 解析和路径连通性；`ip`、`getent`、`ping -6` | extended；按需配置 |
| ipv6 | `ipv6_tcp_bandwidth`、`ipv6_oci` | IPv6 TCP 和 OCI HTTPS 验证；`iperf3 -6`、`curl -6` | extended；按需配置 |
| ipv6 | `ipv6_rdma_perf` | 使用 IPv6 地址/GID 的各 rail RDMA 带宽和延迟 | extended；多主机 |
| ipv6 | `ipv6_nccl_multi_allreduce`、`ipv6_nccl_multi_alltoall` | 使用 IPv6 bootstrap/socket 配置的多主机 NCCL 集合通信 | extended；多主机 |

### 存储验证

| 类别 | 检查 | 内容与主要命令 | 条件 |
|---|---|---|---|
| diagnostics | `storage` | 文件系统容量、条带配置和可选只读 I/O；`df`、`xfs_info`、`lfs`、`fio` | 配置前禁用 |
| diagnostics | `lustre_client` | Lustre 挂载、容量和条带配置；`findmnt`、`lfs` | 需启用并配置已挂载路径 |
| diagnostics | `filesystem_perf` | 本地 NVMe、共享文件系统或 Lustre 的吞吐和 IOPS；`fio` | 需配置任务、路径和负载；写入需要空闲空间 |
| diagnostics | `object_storage` | OCI Object Storage 下载吞吐；`oci os object get` | 需配置存储桶、已有对象、临时目录和读取权限 |
| diagnostics | `object_upload` | OCI Object Storage 上传吞吐和临时对象清理；`oci os object put`、`delete` | 需配置源文件、存储桶、专用前缀、创建/删除权限及受支持的 OCI CLI |

### 分布式 GPU 验证

| 类别 | 检查 | 内容与主要命令 | 条件 |
|---|---|---|---|
| nccl | `nccl_single_alltoall`、`nccl_single_allreduce` | 单机 NCCL 集合通信带宽；`alltoall_perf`、`all_reduce_perf` | 本地主机 |
| onboarding | `placement` | GPU 内存 fabric 和部署组位置；IMDS 查询或配置的清单 | 多主机 |
| onboarding | `imex` | IMEX 服务和多主机成员；节点配置文件、`systemctl`、IMDS | GB200、GB300；多主机 |
| nccl | `nccl_multi_allreduce`、`nccl_multi_alltoall` | 多主机 NCCL 集合通信带宽；通过 `mpirun` 运行 nccl-tests | 多主机 |

`nvbandwidth.cuda_arch` 目前只列出 A10、B300 和 GB300；其他 SKU 即使已安装二进制文件，也需先在 `config/ 中添加架构。GB300 配置了 `nvlink: true`；B300 的部署相关 NVLink 行为尚待验证，因此跳过。多平面 RDMA 的 perftest 命令加上配置的 `ip vrf exec <vrf> numactl -N <node>` 前缀，并使用配置的 IPv6/GID 选项。

`oca_version` 检查每台选定主机的 Oracle Cloud Agent 包版本：读取 `/etc/os-release`，在 Debian/Ubuntu 优先使用 `dpkg-query` 和 snap，在 Oracle Linux/RHEL 系列优先使用 `rpm`，也会探测其他包管理器。检查记录所有检测到的版本和原始输出，默认在所有配置组合中启用；设置 `oca_version.enabled: false` 可关闭。最低版本配置为 `1.64.0`，可通过带引号的数字 `oca_version.min_version` 调整。未配置最低版本或未检测到包时报告 WARN。比较只接受数字版本核心及可选的数字软件包发行号；epoch、预发布和其他后缀无法比较，报告 WARN。该检查不验证服务或插件健康状态。TODO(verify)：在实际 OCI 镜像上确认包名和查询输出；自定义或非软件包安装可能需要额外检测。
