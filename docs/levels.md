# Levels

Levels use an environment prefix and a validation depth. `extended` adds checks to `basic`; the custom-image levels add image and tool gates before running the same Ubuntu checks.

| Level | Checks included | Use |
|---|---|---|
| `ubuntu_basic` | The onboarding checks documented by the GB300 multiplanar and single-plane handover manuals: topology, GPU, NUMA, RDMA, NCCL, local NVMe, GPU bandwidth, stress and DCGM checks | Manual-aligned host handover validation |
| `ubuntu_extended` | `ubuntu_basic` plus project-specific BOM, service, kernel, PCIe, NVLink, clock, SSH, RDMA read/send, burn and network diagnostics | Deeper host and fabric validation |
| `custom_image_basic` | `image_inventory` and `tool_inventory`, then `ubuntu_basic` | Gate and baseline validation for a customer image |
| `custom_image_extended` | `image_inventory` and `tool_inventory`, then `ubuntu_extended` | Gate and extended validation for a customer image |

`basic` is an alias for `ubuntu_basic`; `extended` is an alias for `ubuntu_extended`. The former `standard` name remains only as a compatibility alias and should not be used in new commands.

A10 uses `a10_basic`, `a10_extended`, `a10_custom_image_basic` and `a10_custom_image_extended`. These omit RDMA and multi-host checks because the supported A10 deployment has no RDMA fabric. Storage, Lustre, object storage and optional site-network checks remain opt-in.

The level matrix and parameters are maintained in `config/base.yaml`; the source design is `gputest_levels.xlsx`.
