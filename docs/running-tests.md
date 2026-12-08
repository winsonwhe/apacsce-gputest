# Running tests

List checks:

```bash
python3 -m gputest.cli list
```

Run a profile, preview commands, or use fixtures:

```bash
python3 -m gputest.cli run --sku gb300 --level basic
python3 -m gputest.cli run --sku gb300 --level extended --dry-run
python3 -m gputest.cli run --sku a10 --level basic --mock
```

Select checks explicitly with `--tests name1,name2`. Supply `--nodes host1,host2` for multi-host checks, `--user USER` or `user@host` for SSH identity, and `--hostfile FILE` for a host list. Use `--gpu-count` for a partial GPU host. `--network-mode` overrides automatic IMDS detection.

IPv4 remains the default test profile. Use `--ip-family ipv6` to select the independent IPv6 profile; it runs only checks named in `config/base.yaml` under `ipv6_levels` unless `--tests` is supplied. The IPv6 profile covers address/default-route validation, optional AAAA and path checks, IPv6 TCP/OCI probes, and the IPv6 RDMA/NCCL multi-host entry points. IPv6 endpoints, paths and thresholds are deployment-specific and must be configured before they can pass.

Each run writes JSON, Markdown, and a printable PDF summary plus raw command output below `results/`. The controller history comparison shows each check's status, message, measured metrics, and thresholds across the selected runs, and can download the comparison as a PDF. Use `report` to render an existing result directory. See `doc/advanced-guide.md` for baselines, NCCL launcher options and troubleshooting.
