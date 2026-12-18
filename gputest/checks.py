"""All check functions. Import side-effect: registers checks in core._REGISTRY."""

from __future__ import annotations

import math
import re
import statistics
from copy import deepcopy
from dataclasses import replace

from gputest import multihost_checks, network_checks, optional_checks, parsers  # noqa: F401
from gputest.core import Result, RunContext, check

# ---------------------------------------------------------------------------
# onboarding
# ---------------------------------------------------------------------------

@check("nvidia_smi", category="onboarding")
def nvidia_smi(ctx: RunContext) -> Result:
    """Verify GPU count, model, driver, memory size, ECC state."""
    sku = ctx.sku_config()

    # Choose fixture by SKU so mock mode works for both GB300 and A10
    fixture = f"nvidia_smi_{ctx.sku}.txt" if ctx.sku != "gb300" else "nvidia_smi.txt"

    rr = ctx.run(
        [ctx.config["tools"]["nvidia_smi"],
         "--query-gpu=index,name,driver_version,memory.total,ecc.mode.current",
         "--format=csv,noheader,nounits"],
        mock_fixture=fixture,
    )

    if rr.returncode != 0 and not rr.skipped:
        return Result(
            name="nvidia_smi",
            status="FAIL",
            message=f"nvidia-smi exited {rr.returncode}: {rr.stderr.strip()[:200]}",
            _raw=rr.stdout + rr.stderr,
        )

    parsed = parsers.parse_nvidia_smi_csv(rr.stdout)

    if not parsed:
        if rr.skipped:
            return Result(name="nvidia_smi", status="SKIP", message="dry-run")
        return Result(name="nvidia_smi", status="FAIL",
                      message="no GPU rows parsed from nvidia-smi output",
                      _raw=rr.stdout)

    issues = []
    metrics: dict = {}

    # GPU count
    expected_count = sku.get("gpu_count")
    gpu_count_min = sku.get("gpu_count_min", expected_count)
    actual_count = len(parsed)
    metrics["gpu_count"] = actual_count
    metrics["gpus"] = parsed
    if expected_count and actual_count != expected_count:
        # For A10 a partial host (1-3 GPUs) is acceptable if within [gpu_count_min, gpu_count]
        if gpu_count_min is not None and (actual_count < gpu_count_min or actual_count > expected_count):
            issues.append(
                f"expected {gpu_count_min}-{expected_count} GPUs, found {actual_count}"
            )
        elif gpu_count_min == expected_count:
            issues.append(f"expected {expected_count} GPUs, found {actual_count}")

    # Model pattern
    model_pattern = sku.get("gpu_model_pattern", "")
    models = [g["name"] for g in parsed]
    metrics["gpu_models"] = models
    if model_pattern:
        bad_models = [m for m in models if model_pattern.upper() not in m.upper()]
        if bad_models:
            issues.append(f"unexpected GPU model(s): {bad_models}")

    # Driver version
    drivers = list({g["driver_version"] for g in parsed})
    metrics["driver_versions"] = drivers
    driver_min = sku.get("driver_min", "0")
    for drv in drivers:
        if _version_lt(drv, driver_min):
            issues.append(f"driver {drv} < minimum {driver_min}")

    # Compute capability (informational)
    cap_fixture = f"nvidia_smi_compute_cap_{ctx.sku}.txt"
    rr2 = ctx.run(
        [ctx.config["tools"]["nvidia_smi"], "--query-gpu=compute_cap", "--format=csv,noheader"],
        mock_fixture=cap_fixture,
    )
    if rr2.returncode == 0 and rr2.stdout.strip():
        caps = [ln.strip() for ln in rr2.stdout.splitlines() if ln.strip()]
        metrics["compute_caps"] = caps

    # Memory size
    mem_expected = sku.get("mem_mib_per_gpu")
    if mem_expected:
        for g in parsed:
            mem = g.get("memory_total_mib")
            if mem is None:
                issues.append(f"GPU {g['index']}: memory unavailable")
            elif abs(mem - mem_expected) > sku["memory_tolerance_mib"]:
                issues.append(
                    f"GPU {g['index']}: memory {mem} MiB, expected ~{mem_expected} MiB"
                )
        metrics["mem_mib_per_gpu"] = mem_expected

    # ECC
    ecc_states = list({g.get("ecc_mode", "N/A") for g in parsed})
    metrics["ecc_modes"] = ecc_states

    if issues:
        return Result(
            name="nvidia_smi",
            status="FAIL",
            message="; ".join(issues),
            metrics=metrics,
            _raw=rr.stdout,
        )

    return Result(
        name="nvidia_smi",
        status="PASS",
        message=f"{actual_count}x {model_pattern}, driver {drivers[0]}, ecc={ecc_states[0]}",
        metrics=metrics,
        _raw=rr.stdout,
    )


@check("ssh_connectivity", category="onboarding", requires_multi_host=True)
def ssh_connectivity(ctx: RunContext) -> Result:
    """Check controller->targets and launcher->peers, in parallel through run()."""
    tools = ctx.config['tools']
    jobs = [{'cmd': [tools['hostname']], 'node': n, 'mock_fixture': 'ssh_hostname.txt',
             'timeout': ctx.config['executor']['timeout_s']} for n in ctx.nodes]
    jobs += [{'cmd': [tools['ssh'], '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '--', ctx.ssh_target(n),
                      tools['hostname']], 'node': ctx.nodes[0], 'mock_fixture': 'ssh_hostname.txt',
              'timeout': ctx.config['executor']['timeout_s']} for n in ctx.nodes[1:]]
    results = ctx.run_parallel(jobs)
    links = [f'controller -> {n}' for n in ctx.nodes]
    links += [f'{ctx.nodes[0]} -> {n}' for n in ctx.nodes[1:]]
    failed = [link for link, rr in zip(links, results) if rr.returncode]
    details = [f'{link}: {rr.stderr.strip() or f"exit code {rr.returncode}"}'
               for link, rr in zip(links, results) if rr.returncode]
    raw = '\n'.join(f'{link}: {rr.stdout}{rr.stderr}' for link, rr in zip(links, results))
    return Result('ssh_connectivity', 'SKIP' if ctx.dry_run else ('FAIL' if failed else 'PASS'),
                  'dry-run' if ctx.dry_run else (f'SSH broken: {"; ".join(details)}' if failed else 'controller and launcher SSH OK'),
                  {'nodes_checked': len(ctx.nodes), 'failed_links': failed}, _raw=raw)


@check("fabricmanager", category="onboarding")
def fabricmanager(ctx: RunContext) -> Result:
    """Check nvidia-fabricmanager when required by the configured GPU fabric."""
    if not ctx.sku_config().get("fabricmanager_required", False):
        return Result("fabricmanager", "SKIP",
                      f"not applicable to SKU {ctx.sku!r}: Fabric Manager is not required")
    rr = ctx.run(
        [ctx.config["tools"]["systemctl"], "is-active", "nvidia-fabricmanager"],
        mock_fixture="fabricmanager_active.txt",
    )
    if rr.skipped:
        return Result(name="fabricmanager", status="SKIP", message="dry-run")
    status = rr.stdout.strip()
    if status == "active" and rr.returncode == 0:
        return Result(name="fabricmanager", status="PASS", message="active")
    return Result(
        name="fabricmanager",
        status="FAIL",
        message=f"nvidia-fabricmanager is {status!r} (expected active)",
        _raw=rr.stdout + rr.stderr,
    )


@check("numa_topology", category="onboarding")
def numa_topology(ctx: RunContext) -> Result:
    """Verify the configured minimum NUMA nodes have CPU and memory."""
    rr = ctx.run([ctx.config["tools"]["numactl"], "--hardware"], mock_fixture=f"numactl_{ctx.sku}.txt")
    if rr.skipped:
        return Result(name="numa_topology", status="SKIP", message="dry-run")
    if rr.returncode != 0:
        return Result(name="numa_topology", status="FAIL",
                      message=f"numactl exited {rr.returncode}", _raw=rr.stderr)
    nodes = parsers.parse_numactl_hardware(rr.stdout)
    cpu_nodes = [n for n in nodes if n["cpus"] and n["mem_mb"] > 0]
    metrics = {"numa_nodes_total": len(nodes), "numa_nodes_with_cpu": len(cpu_nodes)}
    if len(cpu_nodes) < ctx.sku_config()["numa_cpu_nodes_min"]:
        return Result(name="numa_topology", status="WARN",
                      message=f"only {len(cpu_nodes)} NUMA node(s) with CPU+memory",
                      metrics=metrics, _raw=rr.stdout)
    return Result(name="numa_topology", status="PASS",
                  message=f"{len(cpu_nodes)} NUMA nodes with CPU+memory",
                  metrics=metrics, _raw=rr.stdout)


def _bom_config(ctx: RunContext) -> dict:
    return ctx.sku_config().get('bom', {})


def _bom_skip(ctx: RunContext, name: str) -> Result | None:
    bom = _bom_config(ctx)
    if not bom or not bom.get('enabled', False):
        return Result(name, 'SKIP',
                      f'no BOM configured for SKU {ctx.sku!r}; set skus.{ctx.sku}.bom.enabled=true')
    return None


def _bom_run(ctx: RunContext, tool: str, args: list[str], fixture: str, raw: list[str], *, sudo: bool = False):
    command = [ctx.config['tools'][tool], *args]
    rr = ctx.run(command, timeout=30, sudo=sudo, mock_fixture=fixture)
    displayed = ['sudo', '-n', *command] if sudo else command
    raw.append(f"$ {' '.join(displayed)}\n{rr.stdout}{rr.stderr}")
    return rr


@check('cpu_inventory', category='onboarding')
def cpu_inventory(ctx: RunContext) -> Result:
    """Collect CPU inventory, validating BOM expectations for non-A10 SKUs."""
    if ctx.sku == 'a10':
        raw = []
        rr = _bom_run(ctx, 'lscpu', [], 'lscpu_a10.txt', raw)
        if rr.skipped:
            return Result('cpu_inventory', 'SKIP', 'dry-run', _raw=''.join(raw))
        if rr.returncode:
            return Result('cpu_inventory', 'WARN', 'lscpu unavailable', _raw=''.join(raw))
        parsed = parsers.parse_lscpu(rr.stdout)
        metrics = {'cpu': {k: parsed[k] for k in ('sockets', 'cpus', 'cores_per_socket')}}
        return Result('cpu_inventory', 'PASS', 'CPU inventory collected', metrics, _raw=''.join(raw))
    if skipped := _bom_skip(ctx, 'cpu_inventory'):
        return skipped
    bom, raw = _bom_config(ctx), []
    rr = _bom_run(ctx, 'lscpu', [], f"lscpu_{bom.get('fixture_prefix', ctx.sku)}.txt", raw)
    if rr.skipped:
        return Result('cpu_inventory', 'SKIP', 'dry-run', _raw=''.join(raw))
    if rr.returncode:
        return Result('cpu_inventory', 'WARN', 'lscpu unavailable', _raw=''.join(raw))
    parsed = parsers.parse_lscpu(rr.stdout)
    issues, warnings = [], []
    expected = {'sockets': bom.get('cpu_sockets'), 'cpus': bom.get('cpu_cores_total')}
    for key, label in (('sockets', 'CPU sockets'), ('cpus', 'logical CPUs')):
        if not expected[key]:
            continue
        if parsed[key] is None:
            warnings.append(f'{label}: value unavailable')
        elif parsed[key] != expected[key]:
            issues.append(f'{label}: expected {expected[key]}, found {parsed[key]}')
    status = 'FAIL' if issues else ('WARN' if warnings else 'PASS')
    return Result('cpu_inventory', status, '; '.join(issues + warnings) or 'CPU inventory matches configured BOM',
                  {'cpu': {k: parsed[k] for k in ('sockets', 'cpus', 'cores_per_socket')}}, _raw=''.join(raw))


@check('memory_inventory', category='onboarding')
def memory_inventory(ctx: RunContext) -> Result:
    """Validate configured system-memory capacity."""
    if skipped := _bom_skip(ctx, 'memory_inventory'):
        return skipped
    bom, raw = _bom_config(ctx), []
    rr = _bom_run(ctx, 'free', ['-b'], f"free_{bom.get('fixture_prefix', ctx.sku)}.txt", raw)
    if rr.skipped:
        return Result('memory_inventory', 'SKIP', 'dry-run', _raw=''.join(raw))
    total = parsers.parse_free_bytes(rr.stdout) if rr.returncode == 0 else None
    if total is None:
        return Result('memory_inventory', 'WARN', 'total system memory unavailable', {'memory_bytes': None}, _raw=''.join(raw))
    expected = bom.get('memory_bytes')
    issues = [] if not expected or total >= expected * 0.95 else [f'memory: expected about {expected} bytes, found {total}']
    return Result('memory_inventory', 'FAIL' if issues else 'PASS', '; '.join(issues) or 'memory inventory matches configured BOM',
                  {'memory_bytes': total}, _raw=''.join(raw))


@check('bom_nic_inventory', category='onboarding')
def bom_nic_inventory(ctx: RunContext) -> Result:
    """Validate configured RDMA, host, and Smart NIC BOM entries."""
    bom, raw = _bom_config(ctx), []
    rr = _bom_run(ctx, 'lspci', ['-D'], f"lspci_{bom.get('fixture_prefix', ctx.sku)}.txt", raw)
    if rr.skipped:
        return Result('bom_nic_inventory', 'SKIP', 'dry-run', _raw=''.join(raw))
    devices = parsers.parse_pci_devices(rr.stdout) if rr.returncode == 0 else []
    if not devices:
        return Result('bom_nic_inventory', 'WARN',
                      'PCI inventory unavailable' if bom.get('enabled')
                      else 'PCI inventory unavailable; BOM expectations are not configured',
                      _raw=''.join(raw))
    issues, metrics = [], {'pci_device_count': len(devices)}
    adapters = []
    for line in devices:
        if re.search(r'\b(?:Ethernet|Network) controller:', line, re.I):
            address, _, description = line.partition(' ')
            adapters.append({'address': address, 'description': description.strip()})
    metrics['network_adapter_count'] = len(adapters)
    metrics['network_adapters'] = adapters
    if adapters:
        metrics['network_adapter_models'] = sorted({item['description'] for item in adapters})
    link_rr = _bom_run(ctx, 'lspci', ['-D', '-vv'], f"lspci_vv_{bom.get('fixture_prefix', ctx.sku)}.txt", raw)
    links = parsers.parse_pci_link_capabilities(link_rr.stdout) if link_rr.returncode == 0 else []
    if links:
        metrics['pcie_links'] = links
        generations = sorted({item['cap_generation'] for item in links if item.get('cap_generation')})
        if generations:
            metrics['pcie_capability_generations'] = generations
            if len(generations) == 1:
                metrics['pcie_capability_generation'] = generations[0]
    for key, label in (('rdma_nic', 'CX8 RDMA NIC'), ('host_nic', 'CX7 host NIC'), ('smart_nic', 'BlueField-3 Smart NIC')):
        pattern, expected = bom.get(f'{key}_pattern'), bom.get(f'{key}_count')
        count = sum(pattern.lower() in line.lower() for line in devices) if pattern else None
        metrics[f'{key}_count'] = count
        if expected and count != expected:
            issues.append(f'{label}: expected {expected}, found {count}')
        speed = bom.get(f'{key}_speed_gbps')
        if speed and pattern and count:
            matches = sum(pattern.lower() in line.lower() and str(speed) in line for line in devices)
            metrics[f'{key}_speed_matches'] = matches
            if matches != count:
                issues.append(f'{label}: expected {speed} Gb/s on {count} device(s), found {matches}')
        if count is not None and speed:
            metrics[f'{key}_model'] = pattern
            metrics[f'{key}_speed_gbps'] = speed
            metrics[f'{key}_aggregate_gbps'] = count * speed
    rdma_count = metrics.get('rdma_nic_count')
    rdma_speed = metrics.get('rdma_nic_speed_gbps')
    if rdma_count is not None and rdma_speed:
        metrics['rdma_nic_per_gpu'] = rdma_count == ctx.sku_config().get('gpu_count')
        rdma_addresses = {line.split()[0] for line in devices
                          if bom.get('rdma_nic_pattern', '').lower() in line.lower()}
        rdma_links = [item for item in links if item.get('address') in rdma_addresses]
        rdma_generations = sorted({item['cap_generation'] for item in rdma_links if item.get('cap_generation')})
        if len(rdma_generations) == 1:
            metrics['rdma_nic_pcie_generation'] = rdma_generations[0]
    if not bom.get('enabled'):
        return Result('bom_nic_inventory', 'WARN',
                      ('NIC inventory collected; BOM expectations are not configured'
                       if adapters else 'no Ethernet or Network controller entries found; BOM expectations are not configured'),
                      metrics, _raw=''.join(raw))
    return Result('bom_nic_inventory', 'FAIL' if issues else 'PASS', '; '.join(issues) or 'NIC inventory matches configured BOM', metrics, _raw=''.join(raw))


@check('local_storage', category='onboarding')
def local_storage(ctx: RunContext) -> Result:
    """Inventory local physical disks, including NVMe and SATA/SCSI devices."""
    bom, raw = _bom_config(ctx), []
    prefix = bom.get('fixture_prefix', ctx.sku)
    lsblk = _bom_run(ctx, 'lsblk', ['-d', '-o', 'NAME,MODEL,SIZE,ROTA,TYPE'], f'lsblk_{prefix}.txt', raw)
    nvme = _bom_run(ctx, 'nvme', ['list'], f'nvme_{prefix}.txt', raw)
    if lsblk.skipped or nvme.skipped:
        return Result('local_storage', 'SKIP', 'dry-run', _raw=''.join(raw))
    disks = parsers.parse_lsblk_disks(lsblk.stdout) if lsblk.returncode == 0 else []
    nvme_rows = parsers.parse_nvme_list(nvme.stdout) if nvme.returncode == 0 else []
    nvme_disks = [disk for disk in disks if disk['device'].split('/')[-1].startswith('nvme')]
    issues, warnings = [], []
    metrics = {'disk_count': len(disks), 'lsblk_count': len(disks), 'nvme_count': len(nvme_disks),
               'nvme_namespace_count': len(nvme_rows), 'disks': disks}
    def size_gb(value):
        match = re.fullmatch(r'(\d+(?:\.\d+)?)([TGMK])(?:i?B)?', value or '', re.I)
        if not match:
            return None
        number, unit = float(match[1]), match[2].upper()
        return number * {'T': 1024, 'G': 1, 'M': 1 / 1024, 'K': 1 / 1024**2}[unit]
    capacities_gb = [size_gb(d['size']) for d in disks]
    capacities_gb = [value for value in capacities_gb if value is not None]
    metrics['disk_capacity_gb'] = capacities_gb
    metrics['disk_capacity_total_gb'] = round(sum(capacities_gb), 2) if capacities_gb else None
    expected_count = bom.get('storage_count', bom.get('nvme_count'))
    expected_capacity_tb = bom.get('storage_capacity_tb', bom.get('nvme_capacity_tb'))
    expected_capacity_gb = bom.get('storage_capacity_gb')
    if not disks:
        warnings.append('no local block disks found' if lsblk.returncode == 0 else 'lsblk disk query failed')
    if nvme.returncode != 0:
        warnings.append('nvme list command failed; NVMe SMART checks unavailable')
    profiles = bom.get('storage_profiles', [])
    matched_profile = None
    if profiles and disks and capacities_gb:
        for profile in profiles:
            count_ok = profile.get('count') in (None, len(disks))
            total_gb = metrics['disk_capacity_total_gb']
            if profile.get('capacity_total_gb') is not None:
                capacity_ok = abs(total_gb - float(profile['capacity_total_gb'])) <= 25
            elif profile.get('capacity_total_tb') is not None:
                capacity_ok = abs(total_gb - float(profile['capacity_total_tb']) * 1024) <= 0.2 * 1024
            else:
                capacity_ok = True
            if count_ok and capacity_ok:
                matched_profile = profile
                break
        metrics['storage_profile'] = matched_profile.get('name') if matched_profile else None
        if matched_profile is None:
            issues.append(f'local storage does not match configured profiles; found {len(disks)} disks, {total_gb:g} GB total')
    elif expected_count and len(disks) != expected_count:
        issues.append(f'local disks: expected {expected_count}, found {len(disks)}')
    if (expected_capacity_tb or expected_capacity_gb) and capacities_gb:
        expected_gb = (float(expected_capacity_gb) if expected_capacity_gb is not None
                       else float(expected_capacity_tb) * 1024)
        if any(abs(value - expected_gb) > 25 for value in capacities_gb):
            expected_text = f'{expected_capacity_gb:g} GB' if expected_capacity_gb is not None else f'{expected_capacity_tb:g} TB'
            issues.append(f'local disk capacity: expected about {expected_text} per disk, found {capacities_gb} GB')
    smart_errors, smart_log_entries, smart_counters_seen = [], [], False
    for row in nvme_rows:
        # NVMe SMART logs require access to the controller device on many hosts.
        # Use non-interactive sudo so remote checks can collect counters without
        # hanging for a password; a denied sudo remains a visible WARN below.
        smart = _bom_run(ctx, 'nvme', ['smart-log', row['device']], f'nvme_smart_{prefix}.txt', raw,
                         sudo=True)
        parsed = parsers.parse_nvme_smart_log(smart.stdout) if smart.returncode == 0 else {}
        smart_counters_seen = smart_counters_seen or any(key in parsed for key in ('critical_warning', 'media_errors', 'num_err_log_entries'))
        for key in ('critical_warning', 'media_errors'):
            if parsed.get(key) not in (None, 0):
                smart_errors.append(f"{row['device']} {key}={parsed[key]}")
        # This is a cumulative controller error-log count.  A non-zero value
        # can describe historical transport/controller events and is not by
        # itself evidence of current media failure.
        if parsed.get('num_err_log_entries') not in (None, 0):
            smart_log_entries.append(f"{row['device']} num_err_log_entries={parsed['num_err_log_entries']}")
    if smart_errors:
        issues.append('NVMe SMART errors: ' + ', '.join(smart_errors))
    if smart_log_entries:
        warnings.append('NVMe SMART error log entries: ' + ', '.join(smart_log_entries))
    elif nvme_rows and not smart_counters_seen:
        warnings.append('NVMe SMART error counters unavailable')
    if not bom.get('enabled') and not (expected_count or expected_capacity_tb or expected_capacity_gb or profiles):
        warnings.append('local storage collected; BOM expectations are not configured')
    status = 'FAIL' if issues else ('WARN' if warnings else 'PASS')
    total_tb = (metrics['disk_capacity_total_gb'] or 0) / 1024
    total_text = f'{total_tb:g} TB' if total_tb >= 1 else f'{metrics["disk_capacity_total_gb"]:g} GB'
    if capacities_gb and len(set(round(value, 1) for value in capacities_gb)) == 1:
        per_disk = capacities_gb[0] / 1024 if capacities_gb[0] >= 1024 else capacities_gb[0]
        unit = 'TB' if capacities_gb[0] >= 1024 else 'GB'
        summary = f'{len(disks)} local disks, {per_disk:g} {unit} per disk, {total_text} total'
    elif capacities_gb:
        summary = f'{len(disks)} local disks, {total_text} total'
    else:
        summary = f'{len(disks)} local disks'
    details = '; '.join(issues + warnings)
    return Result('local_storage', status, f'{summary}; {details}' if details else summary,
                  metrics, _raw=''.join(raw))


@check('local_nvme', category='onboarding')
def local_nvme(ctx: RunContext) -> Result:
    """Compatibility alias for local_storage."""
    result = local_storage(ctx)
    result.name = 'local_nvme'
    return result


@check('rack_capacity', category='onboarding')
def rack_capacity(ctx: RunContext) -> Result:
    """Validate the configured maximum number of hosts selected from one rack."""
    if skipped := _bom_skip(ctx, 'rack_capacity'):
        return skipped
    bom = _bom_config(ctx)
    limit = bom.get('rack_max_hosts')
    selected = len(ctx.nodes) or 1
    if not limit:
        return Result('rack_capacity', 'SKIP', 'rack host limit is not configured')
    if selected > limit:
        return Result('rack_capacity', 'FAIL', f'rack hosts: expected at most {limit}, selected {selected}', {'selected': selected, 'limit': limit})
    return Result('rack_capacity', 'PASS', f'{selected} host(s) within rack limit {limit}', {'selected': selected, 'limit': limit})


@check('bom_inventory', category='onboarding')
def bom_inventory(ctx: RunContext) -> Result:
    """Compatibility aggregate for the split BOM inventory checks."""
    if skipped := _bom_skip(ctx, 'bom_inventory'):
        return skipped
    results = [cpu_inventory(ctx), memory_inventory(ctx), bom_nic_inventory(ctx), local_storage(ctx), rack_capacity(ctx)]
    statuses = [r.status for r in results]
    status = 'FAIL' if 'FAIL' in statuses else ('WARN' if 'WARN' in statuses else ('SKIP' if all(s == 'SKIP' for s in statuses) else 'PASS'))
    metrics = {'checks': [r.name for r in results], 'statuses': statuses}
    for result in results:
        metrics.update(result.metrics)
    return Result('bom_inventory', status, '; '.join(r.message for r in results if r.message),
                  metrics, _raw='\n'.join(r._raw for r in results))


@check("rdma_link", category="onboarding")
def rdma_link(ctx: RunContext) -> Result:
    """Compatibility alias for the shared device/VRF discovery check."""
    result = multihost_checks.rdma_iface(ctx)
    result.name = 'rdma_link'
    devices = next(iter(result.metrics['devices'].values()), [])
    result.metrics.update(active_hca_count=len(devices), active_hcas=[d['hca'] for d in devices])
    return result


@check('gpu_topology', category='onboarding')
def gpu_topology(ctx: RunContext) -> Result:
    rr = ctx.run([ctx.config['tools']['nvidia_smi'], 'topo', '-m'],
                 mock_fixture=f'gpu_topology_{ctx.sku}.txt')
    parsed = parsers.parse_gpu_topology(rr.stdout)
    net = ctx.network_config()
    expected_nics = len(net['vf_rails']) if ctx.network_mode == 'multiplanar' else net['expected_active_hcas']
    issues = []
    if rr.returncode:
        issues.append(f'topology command exited {rr.returncode}')
    if len(parsed['gpus']) != ctx.sku_config()['gpu_count']:
        issues.append('missing or unexpected GPU in topology output')
    if len(parsed['nics']) < expected_nics:
        issues.append('missing NIC in topology output')
    return Result('gpu_topology', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'GPU/NIC topology complete'),
                  parsed, _raw=rr.stdout + rr.stderr)


@check('numa_affinity', category='onboarding')
def numa_affinity(ctx: RunContext) -> Result:
    """Validate that nvidia-smi reports CPU and NUMA affinity per GPU."""
    rr = ctx.run([ctx.config['tools']['nvidia_smi'], 'topo', '-m'],
                 mock_fixture=f'gpu_topology_{ctx.sku}.txt')
    parsed = parsers.parse_gpu_topology_affinity(rr.stdout)
    if ctx.dry_run:
        return Result('numa_affinity', 'SKIP', 'dry-run', parsed)
    if rr.returncode:
        return Result('numa_affinity', 'FAIL', f'topology command exited {rr.returncode}', parsed,
                      _raw=rr.stdout + rr.stderr)
    expected = ctx.sku_config()['gpu_count']
    rows = parsed['rows']
    if not parsed['available']:
        return Result('numa_affinity', 'WARN', 'CPU/NUMA affinity columns unavailable', parsed,
                      _raw=rr.stdout)
    issues = []
    if len(rows) != expected:
        issues.append(f'expected affinity for {expected} GPUs, found {len(rows)}')
    if any(not row['cpu_affinity'] or row['numa_affinity'] in ('N/A', 'N/A.')
           for row in rows.values()):
        issues.append('one or more GPUs have incomplete CPU/NUMA affinity')
    return Result('numa_affinity', 'FAIL' if issues else 'PASS',
                  '; '.join(issues) or 'GPU CPU/NUMA affinity reported', parsed,
                  _raw=rr.stdout + rr.stderr)


def _diagnostic_result(ctx, name, cmd, fixture, parser=None, *, warn_on=None):
    """Run a read-only diagnostic and normalize unavailable tools to SKIP."""
    rr = ctx.run(cmd, timeout=ctx.config.get('diagnostics', {}).get('timeout_s', 30),
                 mock_fixture=fixture)
    if rr.skipped:
        return Result(name, 'SKIP', 'dry-run')
    if rr.returncode == 127:
        return Result(name, 'SKIP', f'tool unavailable: {rr.stderr.strip()}', _raw=rr.stderr)
    if rr.returncode:
        return Result(name, 'FAIL', f'exited {rr.returncode}: {rr.stderr.strip()[-300:]}',
                      _raw=rr.stdout + rr.stderr)
    metrics = parser(rr.stdout) if parser else {}
    bad = warn_on(metrics) if warn_on else False
    return Result(name, 'WARN' if bad else 'PASS',
                  'diagnostic findings detected' if bad else 'no diagnostic findings',
                  metrics, _raw=rr.stdout + rr.stderr)


@check('kernel_xid', category='onboarding')
def kernel_xid(ctx: RunContext) -> Result:
    """Scan kernel logs for NVIDIA Xid events; codes are retained verbatim."""
    cmd = [ctx.config['tools'].get('journalctl', 'journalctl'), '-k', '--no-pager', '-b']
    result = _diagnostic_result(ctx, 'kernel_xid', cmd, 'kernel_log.txt', parsers.parse_xid_events,
                                warn_on=lambda m: bool(m))
    events = result.metrics if isinstance(result.metrics, list) else []
    result.metrics = {'events': events, 'codes': [e['code'] for e in events],
                      'event_count': len(events)}
    if events and result.status == 'WARN':
        result.message = 'NVIDIA Xid events: ' + ', '.join(str(e['code']) for e in events)
    return result


@check('ecc_remap', category='onboarding')
def ecc_remap(ctx: RunContext) -> Result:
    """Check ECC counters, retired pages and row-remapper pending/failure state."""
    cmd = [ctx.config['tools']['nvidia_smi'], '-q', '-d', 'ECC,REMAP,RETIRED_PAGES']
    rr = ctx.run(cmd, mock_fixture='nvidia_smi_health.txt')
    if rr.skipped:
        return Result('ecc_remap', 'SKIP', 'dry-run')
    if rr.returncode == 127:
        return Result('ecc_remap', 'SKIP', 'nvidia-smi unavailable', _raw=rr.stderr)
    fields = parsers.parse_nvidia_smi_key_value(rr.stdout)
    bad_fields, warning_fields = {}, {}
    for key, values in fields.items():
        low = ' '.join(values).lower()
        if any(token in key for token in ('uncorrectable', 'retired', 'pending', 'failure', 'correctable')):
            numbers = [int(x) for x in re.findall(r'\d+', low)]
            finding = (numbers and max(numbers) > 0) or any(x in low for x in ('pending', 'failure', 'yes'))
            if finding:
                (warning_fields if 'correctable' in key and 'uncorrectable' not in key else bad_fields)[key] = values
    status = 'FAIL' if bad_fields else ('WARN' if warning_fields else 'PASS')
    message = ('ECC/row-remap failures detected' if bad_fields else
               'correctable ECC events detected' if warning_fields else 'ECC and row-remap healthy')
    return Result('ecc_remap', status, message,
                  {'fields': fields, 'findings': bad_fields, 'warnings': warning_fields},
                  _raw=rr.stdout + rr.stderr)


@check('pcie_link', category='onboarding')
def pcie_link(ctx: RunContext) -> Result:
    """Report current PCIe generation/width and AER counters."""
    cmd = [ctx.config['tools']['nvidia_smi'], '-q']
    return _diagnostic_result(ctx, 'pcie_link', cmd, 'nvidia_smi_pcie.txt', parsers.parse_pcie_link,
                              warn_on=lambda m: any(v > 0 for v in m.get('aer', {}).values()))


@check('nvlink', category='onboarding')
def nvlink(ctx: RunContext) -> Result:
    """Check NVLink link state and error counters on NVLink-capable SKUs."""
    if not ctx.sku_config().get('nvlink', False):
        return Result('nvlink', 'SKIP', 'not applicable: NVLink is not enabled for this SKU')
    return _diagnostic_result(ctx, 'nvlink', [ctx.config['tools']['nvidia_smi'], 'nvlink', '-s'],
                              'nvidia_smi_nvlink.txt', parsers.parse_nvlink_status,
                              warn_on=lambda m: any(v > 0 for v in m.get('errors', {}).values()))


def _clock_event_query(ctx):
    """Try the current query name, then the legacy name on command failure."""
    raw = []
    for field in ('clocks_event_reasons.active', 'clocks_throttle_reasons.active'):
        rr = ctx.run([ctx.config['tools']['nvidia_smi'], f'--query-gpu=index,{field}',
                      '--format=csv,noheader'],
                     timeout=ctx.config.get('diagnostics', {}).get('timeout_s', 30),
                     mock_fixture='nvidia_smi_throttle.txt')
        raw.append(rr.stdout + rr.stderr)
        if rr.skipped or rr.returncode in (0, 127):
            break
    return rr, '\n'.join(raw)


@check('clocks_throttle', category='onboarding')
def clocks_throttle(ctx: RunContext) -> Result:
    """Capture an instantaneous snapshot of hardware clock-event reasons."""
    rr, raw = _clock_event_query(ctx)
    if rr.skipped:
        return Result('clocks_throttle', 'SKIP', 'dry-run')
    if rr.returncode == 127:
        return Result('clocks_throttle', 'SKIP', 'nvidia-smi unavailable', _raw=raw)
    if rr.returncode:
        return Result('clocks_throttle', 'WARN', 'clock-event query unavailable', _raw=raw)
    metrics = parsers.parse_clock_event_reasons(rr.stdout)
    findings = {gpu: row for gpu, row in metrics['gpus'].items() if int(row['hardware_mask'], 16)}
    incomplete = not metrics['gpus'] or bool(metrics['invalid_rows'])
    message = ('hardware clock-event reasons detected' if findings else
               'clock-event output incomplete or unrecognized' if incomplete else
               'no hardware clock-event reasons in snapshot')
    return Result('clocks_throttle', 'WARN' if findings or incomplete else 'PASS',
                  message, metrics, _raw=raw)


@check('software_versions', category='onboarding')
def software_versions(ctx: RunContext) -> Result:
    """Collect driver/CUDA/VBIOS/NIC/OFED/DCGM/Fabric Manager versions."""
    commands = [
        ([ctx.config['tools']['nvidia_smi'], '--query-gpu=driver_version,vbios_version', '--format=csv,noheader'], 'nvidia_smi_health.txt'),
        ([ctx.config['tools'].get('nvcc', 'nvcc'), '--version'], 'version_nvcc.txt'),
        ([ctx.config['tools'].get('ofed_info', 'ofed_info'), '-s'], 'version_ofed.txt'),
        ([ctx.config['tools']['dcgmi'], '--version'], 'version_dcgmi.txt'),
        ([ctx.config['tools'].get('ibv_devinfo', 'ibv_devinfo'), '--version'], 'version_nic.txt'),
    ]
    if ctx.sku_config().get('fabricmanager_required', False):
        commands.append(([ctx.config['tools'].get('fabricmanager', 'nvidia-fabricmanager'), '--version'],
                         'version_fabricmanager.txt'))
    raw, versions, missing = [], {}, []
    for cmd, fixture in commands:
        rr = ctx.run(cmd, mock_fixture=fixture)
        raw.append(rr.stdout + rr.stderr)
        if rr.skipped:
            return Result('software_versions', 'SKIP', 'dry-run')
        if rr.returncode == 127:
            missing.append(cmd[0]); continue
        if rr.returncode == 0:
            versions[cmd[0]] = rr.stdout.strip()
    vbios_versions, driver_versions = [], []
    nvidia_output = versions.get(ctx.config['tools']['nvidia_smi'], '')
    for line in nvidia_output.splitlines():
        fields = [part.strip() for part in line.split(',', 1)]
        if len(fields) == 2:
            if fields[0]:
                driver_versions.append(fields[0])
            if fields[1]:
                vbios_versions.append(fields[1])
    metrics = {'versions': versions, 'unavailable': missing,
               'driver_versions': sorted(set(driver_versions)),
               'vbios_versions': sorted(set(vbios_versions))}
    status = 'WARN' if missing else 'PASS'
    return Result('software_versions', status,
                  ('unavailable: ' + ', '.join(missing)) if missing else 'version inventory collected',
                  metrics, _raw='\n'.join(raw))


@check('gpudirect_rdma', category='rdma')
def gpudirect_rdma(ctx: RunContext) -> Result:
    """Verify nvidia-peermem and that perftest exposes CUDA mode."""
    module = ctx.run([ctx.config['tools'].get('lsmod', 'lsmod')], mock_fixture='lsmod.txt')
    probe = ctx.run([ctx.config['tools']['ib_write_bw'], '--help'], mock_fixture='ib_write_bw_help.txt')
    if module.skipped or probe.skipped:
        return Result('gpudirect_rdma', 'SKIP', 'dry-run')
    loaded = bool(re.search(r'^nvidia_peermem\b', module.stdout, re.MULTILINE))
    supports_cuda = '--use_cuda' in (probe.stdout + probe.stderr)
    if probe.returncode == 127:
        return Result('gpudirect_rdma', 'SKIP', 'ib_write_bw unavailable', _raw=probe.stderr)
    status = 'PASS' if loaded and supports_cuda else 'FAIL'
    return Result('gpudirect_rdma', status,
                  'nvidia-peermem loaded and ib_write_bw supports --use_cuda' if status == 'PASS'
                  else 'GPUDirect RDMA prerequisites missing',
                  {'nvidia_peermem_loaded': loaded, 'ib_write_bw_use_cuda': supports_cuda},
                  _raw=module.stdout + probe.stdout + module.stderr + probe.stderr)


def _prepare(ctx, name, section, cmake_flags=()):
    """Use an installed binary, or clone/build at the configured source path."""
    import shutil
    from pathlib import Path

    cfg = ctx.config[section]
    tool = ctx.config['tools'][name]
    if ctx.target_node:
        # Remote binaries are provisioned beforehand; do not inspect/build on the controller.
        return tool, None
    installed = shutil.which(tool)
    if not ctx.mock and not ctx.dry_run and installed:
        return str(Path(installed).resolve()), None
    if not cfg.get('build_if_missing', False):
        return tool, None
    source = Path(cfg['source_dir']).resolve()
    nvcc = str(Path(ctx.config['cuda']['path']) / 'bin/nvcc')
    tools = ctx.config['tools']
    deps = [tools['git'], tools['make'] if section == 'gpu_burn' else tools['cmake'], nvcc]
    if not ctx.dry_run and not ctx.mock:
        missing = [d for d in deps if not shutil.which(d)]
        if missing:
            return tool, Result(section, 'SKIP', 'missing build tools: ' + ', '.join(missing))
    commands = []
    if not source.exists():
        if not ctx.dry_run and not ctx.mock:
            source.parent.mkdir(parents=True, exist_ok=True)
        commands.append([tools['git'], 'clone', '--depth', '1', cfg['repository'], str(source)])
    if section == 'gpu_burn':
        arch = str(cfg['compute_capability'][ctx.sku]).removeprefix('sm_')
        commands.append([tools['make'], '-C', str(source), f'COMPUTE={arch}',
                         'CUDAPATH=' + ctx.config['cuda']['path']])
    else:
        commands.extend([
            [tools['cmake'], '-S', str(source), '-B', str(source / 'build'),
             '-DCMAKE_CUDA_COMPILER=' + nvcc, *cmake_flags],
            [tools['cmake'], '--build', str(source / 'build'), '-j', str(cfg['build_jobs'])],
        ])
    for cmd in commands:
        rr = ctx.run(cmd, timeout=cfg['build_timeout_s'], mock_fixture='build.txt')
        if rr.returncode:
            return tool, Result(section, 'SKIP' if rr.returncode == 127 else 'FAIL',
                                f'build command failed: {cmd[0]}: {rr.stderr[-300:]}')
    return tool, None


def _command_problem(name, rr):
    if rr.skipped:
        return Result(name, 'SKIP', 'dry-run')
    if rr.returncode == 127:
        return Result(name, 'SKIP', f'tool unavailable: {rr.stderr.strip()}')
    if rr.returncode:
        return Result(name, 'FAIL', f'exited {rr.returncode}: {rr.stderr.strip()[-300:]}',
                      _raw=rr.stdout + rr.stderr)
    return None


@check('gpu_burn', category='burn')
def gpu_burn(ctx: RunContext) -> Result:
    """Stress GPUs, retain errors, compare throughput, and sample temperature/power."""
    from pathlib import Path

    from gputest.core import run_sampled

    cfg = ctx.config['gpu_burn']
    # Xid is cumulative in the kernel log. Capture both sides so a pre-existing
    # event does not get misreported as a burn-induced failure.
    log_cmd = [ctx.config['tools'].get('journalctl', 'journalctl'), '-k', '--no-pager', '-b']
    xid_before = ctx.run(log_cmd, mock_fixture='kernel_log.txt')
    backend = cfg['backend']
    selection = cfg.get('gpus', [])
    env = {'CUDA_VISIBLE_DEVICES': ','.join(map(str, selection))} if selection else None
    cwd = None
    if backend == 'gpu-burn':
        tool, problem = _prepare(ctx, 'gpu-burn', 'gpu_burn')
        if problem:
            return problem
        # gpu-burn loads compare.ptx relative to its working directory.
        cwd = Path(tool).resolve().parent
        cmd = [str(Path(tool).resolve()), '-m', f"{cfg['memory_percentage']}%"]
        if cfg['tensor_core']:
            cmd.append('-tc')
        if cfg['double']:
            cmd.append('-d')
        fixture = 'gpu_burn.txt'
    elif backend == 'gpu-fryer':
        cmd = [ctx.config['tools']['gpu_fryer']]
        if selection:
            # https://github.com/huggingface/gpu-fryer/blob/main/src/main.rs (Args.gpus)
            cmd += ['--gpus', ','.join(map(str, selection))]
        env = None
        nvml = cfg.get('nvml_lib_path') or cfg.get('nvml_lib_' + ctx.sku_config()['arch'])
        if nvml:
            cmd += ['--nvml-lib-path', nvml]
        fixture = 'gpu_fryer.txt'
    else:
        return Result('gpu_burn', 'FAIL', f'unknown backend: {backend}')
    duration = ctx.burn_duration_s('gpu_fryer' if backend == 'gpu-fryer' else 'gpu_burn')
    if ctx.target_node:
        from pathlib import PurePosixPath
        remote_path = PurePosixPath(tool if backend == 'gpu-burn' else cmd[0])
        if backend == 'gpu-burn' and '/' in str(remote_path):
            cwd = str(remote_path.parent)
            cmd[0] = './' + remote_path.name
        else:
            cwd = None
    cmd.append(str(duration))
    rr, samples, sample_error = run_sampled(
        ctx, cmd, timeout=duration + cfg['timeout_margin_s'],
        fixture=fixture, cwd=cwd, env=env,
    )
    xid_after = ctx.run(log_cmd, mock_fixture='kernel_log.txt')
    throttle_rr, _ = _clock_event_query(ctx)
    problem = _command_problem('gpu_burn', rr)
    if problem and problem.status == 'SKIP':
        return problem
    parsed = parsers.parse_gpu_burn(rr.stdout + '\n' + rr.stderr)
    gpus = parsed['per_gpu']
    # wilicc progress vectors follow CUDA_VISIBLE_DEVICES order.
    if selection and backend == 'gpu-burn':
        for gpu in gpus:
            if gpu['gpu_id'] < len(selection):
                gpu['gpu_id'] = selection[gpu['gpu_id']]
    expected = len(selection) if selection else ctx.sku_config()['gpu_count']
    issues = []
    if problem:
        issues.append(problem.message)
    if len(gpus) != expected:
        issues.append(f'expected {expected} GPU results, parsed {len(gpus)}')
    if parsed['errors']:
        issues.append(f"GPU errors detected (counter: {parsed['error_count']})")
    rates = [g['gflops'] for g in gpus]
    mean = statistics.mean(rates) if rates else 0
    for gpu in gpus:
        deviation = abs(gpu['gflops'] - mean) / mean * 100 if mean > 0 else 100
        if gpu['gflops'] <= 0 or deviation > cfg['perf_deviation_threshold_pct']:
            issues.append(f"GPU {gpu['gpu_id']}: throughput deviation {deviation:.1f}%")
    peaks = parsers.parse_gpu_samples(samples)
    if selection:
        peaks = {k: v for k, v in peaks.items() if int(k) in selection}
    metrics = {'duration_s': duration, 'backend': backend, 'gpu_count': len(gpus), 'per_gpu': gpus,
               'mean_gflops': mean, 'per_gpu_gflops': rates, 'sampled_peaks': peaks,
               'numerical_error_check': backend == 'gpu-burn'}
    before_events = parsers.parse_xid_events(xid_before.stdout)
    after_events = parsers.parse_xid_events(xid_after.stdout)
    before_counts = {}
    for event in before_events:
        before_counts[event['code']] = before_counts.get(event['code'], 0) + 1
    xid_delta = []
    remaining = dict(before_counts)
    for event in after_events:
        if remaining.get(event['code'], 0):
            remaining[event['code']] -= 1
        else:
            xid_delta.append(event)
    metrics['xid_before'] = before_events
    metrics['xid_after'] = after_events
    metrics['xid_delta'] = xid_delta
    if xid_delta:
        issues.append('new kernel Xid event(s): ' + ', '.join(str(e['code']) for e in xid_delta))
    throttle = parsers.parse_clock_event_reasons(throttle_rr.stdout)
    metrics['clock_event_snapshot'] = throttle
    selected_ids = {str(gpu['gpu_id']) for gpu in gpus}
    findings = {gpu: row for gpu, row in throttle['gpus'].items()
                if gpu in selected_ids and int(row['hardware_mask'], 16)}
    if findings:
        issues.append('hardware clock-event reasons in post-burn snapshot: ' + str(findings))
    if (throttle_rr.returncode or throttle_rr.skipped or throttle['invalid_rows']
            or not selected_ids.issubset(throttle['gpus'])):
        warning = 'post-burn clock-event snapshot unavailable or incomplete'
        sample_error = f'{sample_error}; {warning}' if sample_error else warning
    for field in ('temp_c', 'power_w'):
        values = [g[field] for g in peaks.values() if field in g]
        if values:
            metrics['peak_' + field] = max(values)
    if not sample_error and any(
        field not in peaks.get(str(gpu['gpu_id']), {})
        for gpu in gpus for field in ('temp_c', 'power_w')
    ):
        sample_error = 'temperature/power samples incomplete for tested GPUs'
    if sample_error:
        metrics['sampling_warning'] = sample_error
    status = 'FAIL' if issues else ('WARN' if sample_error else 'PASS')
    message = '; '.join(issues) or f'{len(gpus)} GPUs, {mean:.0f} mean GFlop/s'
    if sample_error:
        message += '; ' + sample_error
    if backend == 'gpu-fryer':
        message += '; gpu-fryer does not validate numerical errors'
    return Result('gpu_burn', status, message, metrics, _raw=rr.stdout + rr.stderr)


@check('gpu_fryer', category='burn')
def gpu_fryer(ctx: RunContext) -> Result:
    """Run the gpu-fryer backend as an explicit alternative burn check."""
    config = deepcopy(ctx.config)
    config['gpu_burn']['backend'] = 'gpu-fryer'
    result = gpu_burn(replace(ctx, config=config))
    result.name = 'gpu_fryer'
    return result


@check('nvbandwidth', category='bandwidth')
def nvbandwidth(ctx: RunContext) -> Result:
    """Measure configured SUM bandwidths; optionally launch documented MPI tests."""
    cfg = ctx.config['nvbandwidth']
    sku = cfg['tests'].get(ctx.sku, {})
    names = sku.get('test_names', [])
    if not names:
        return Result('nvbandwidth', 'SKIP', 'no tests configured for this SKU')
    multi = cfg.get('multinode', False)
    if multi and (ctx.sku != 'gb300' or len(ctx.nodes) < 2):
        return Result('nvbandwidth', 'SKIP', 'multi-node NVLink requires GB300 and >=2 hosts')
    if any(n.startswith('multinode_') != multi for n in names):
        return Result('nvbandwidth', 'FAIL', 'test names must match multinode setting')
    if multi:
        inventory = multihost_checks._inventory(ctx)
        gmfs = {entry.get('gmf') for entry in inventory.values()}
        if not ctx.dry_run and (None in gmfs or '' in gmfs or len(gmfs) != 1):
            return Result('nvbandwidth', 'FAIL', 'multi-node NVLink must stay inside one GMF')
        imex = multihost_checks.imex(ctx, inventory=inventory)
        if imex.status == 'FAIL':
            return Result('nvbandwidth', 'FAIL', imex.message, _raw=imex._raw)
    flags = ['-DCMAKE_CUDA_ARCHITECTURES=' + str(cfg['cuda_arch'][ctx.sku]),
             '-DMULTINODE=' + ('1' if multi else '0')]
    tool, problem = _prepare(ctx, 'nvbandwidth', 'nvbandwidth', flags)
    if problem:
        return problem
    metrics, issues, raw = {}, [], []
    skipped = []
    uncalibrated = False
    for name in names:
        cmd = [tool, '-t', name]
        if multi:
            # https://github.com/NVIDIA/nvbandwidth#multi-node-support
            # One MPI rank per GPU; IMEX must already be configured on every host.
            ranks = ctx.sku_config()['gpu_count']
            cmd = [ctx.config['tools']['mpirun'], '--host', ','.join(ctx.nodes),
                   '--map-by', f'ppr:{ranks}:node', '-np', str(ranks * len(ctx.nodes)),
                   *cfg['mpi_args'], *cmd]
        rr = ctx.run(cmd, timeout=cfg['timeout_s'], mock_fixture=f'nvbandwidth_{ctx.sku}.txt')
        problem = _command_problem('nvbandwidth', rr)
        if problem and not ctx.dry_run:
            return problem
        if ctx.dry_run:
            continue
        raw.append(rr.stdout + rr.stderr)
        parsed = parsers.parse_nvbandwidth(rr.stdout, name)
        value = parsed['sum_gbs']
        metrics[name + '_sum_gbs'] = value
        # Keep the per-GPU rows from nvbandwidth so reports show the useful
        # measurements even when another configured test is waived (for
        # example A10 hosts without GPU P2P).
        if parsed.get('rows'):
            metrics[name + '_rows'] = parsed['rows']
        threshold = sku.get('thresholds', {}).get(name)
        if parsed['waived']:
            skipped.append(name)
            metrics[name + '_waived_reason'] = parsed['waived_reason']
            continue
        if threshold is None:
            uncalibrated = True
        if value is None:
            issues.append(f'{name}: no SUM parsed')
        elif (not math.isfinite(value) or value <= 0 or
              (threshold is not None and value < threshold)):
            issues.append(f'{name}: {value:.1f} GB/s below configured minimum')
    metrics['uncalibrated'] = uncalibrated
    if ctx.dry_run:
        status, message = 'SKIP', 'dry-run'
    elif issues:
        status, message = 'FAIL', '; '.join(issues)
    elif skipped and not any(metrics.get(name + '_sum_gbs') is not None for name in names):
        status, message = 'SKIP', 'all configured tests waived: ' + ', '.join(skipped)
    elif uncalibrated:
        status, message = 'WARN', 'some SUM thresholds unset'
    else:
        measured = [f'{name}={metrics[name + "_sum_gbs"]:.2f} GB/s'
                    for name in names if metrics.get(name + '_sum_gbs') is not None]
        message = 'measured SUMs: ' + ', '.join(measured) if measured else 'all SUM thresholds met'
        if skipped:
            message += '; waived tests: ' + ', '.join(skipped)
        status = 'PASS'
    return Result('nvbandwidth', status,
                  message,
                  metrics, _raw='\n'.join(raw))


@check('babelstream', category='bandwidth')
def babelstream(ctx: RunContext) -> Result:
    """Run CUDA BabelStream separately for each selected GPU."""
    cfg = ctx.config['babelstream']
    # https://github.com/UoB-HPC/BabelStream/blob/main/src/cuda/model.cmake
    flags = ['-DMODEL=cuda', '-DCUDA_ARCH=' + cfg['cuda_arch'][ctx.sku]]
    tool, problem = _prepare(ctx, 'babelstream', 'babelstream', flags)
    if problem:
        return problem
    devices = cfg.get('gpus') or list(range(ctx.sku_config()['gpu_count']))
    per_gpu, issues, raw = {}, [], []
    uncalibrated = False
    for gpu in devices:
        rr = ctx.run([tool, '--device', str(gpu)], timeout=cfg['timeout_s'],
                     mock_fixture=f'babelstream_{ctx.sku}.txt')
        problem = _command_problem('babelstream', rr)
        if problem and not ctx.dry_run:
            if 'no kernel image is available for execution on the device' in (rr.stdout + rr.stderr).lower():
                problem.message += (f'; CUDA binary may not support this GPU; rebuild BabelStream '
                                    f'for {cfg["cuda_arch"][ctx.sku]}')
            return problem
        if ctx.dry_run:
            continue
        raw.append(f'GPU {gpu}\n' + rr.stdout + rr.stderr)
        benches = parsers.parse_babelstream(rr.stdout)['benchmarks']
        per_gpu[str(gpu)] = benches
        for name in ('copy', 'mul', 'add', 'triad', 'dot'):
            if name + '_min_gbs' not in cfg['thresholds'].get(ctx.sku, {}):
                uncalibrated = True
            values = benches.get(name, [])
            if len(values) != 1:
                issues.append(f'GPU {gpu} {name}: missing or ambiguous benchmark')
            elif (not math.isfinite(values[0]) or
                  values[0] <= 0 or values[0] < cfg['thresholds'].get(ctx.sku, {}).get(name + '_min_gbs', 0)):
                issues.append(f'GPU {gpu} {name}: {values[0]:.1f} GB/s below minimum')
    metrics = {'gpu_count': len(per_gpu), 'per_gpu': per_gpu, 'uncalibrated': uncalibrated}
    for name in ('copy', 'mul', 'add', 'triad', 'dot'):
        values = [b[name][0] for b in per_gpu.values() if b.get(name)]
        if values:
            mean = statistics.mean(values)
            metrics[name + '_mean_gbs'] = mean
            metrics[name + '_spread_gbs'] = max(values) - min(values)
            metrics[name + '_spread_pct'] = (max(values) - min(values)) / mean * 100 if mean else 0
    return Result('babelstream', 'SKIP' if ctx.dry_run else ('FAIL' if issues else ('WARN' if uncalibrated else 'PASS')),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or f'{len(devices)} GPUs benchmarked' + ('; some thresholds unset' if uncalibrated else '')),
                  metrics, _raw='\n'.join(raw))


@check('storage', category='diagnostics')
def storage(ctx: RunContext) -> Result:
    """Inspect the configured filesystem and optionally run read-only fio."""
    cfg = ctx.config.get('storage', {})
    path = cfg.get('path')
    if not cfg.get('enabled', False) or not path:
        return Result('storage', 'SKIP', 'storage validation is disabled or no path configured')
    tools = ctx.config['tools']
    commands = [
        ([tools.get('df', 'df'), '-hT', path], 'filesystem usage'),
        ([tools.get('xfs_info', 'xfs_info'), path], 'XFS geometry'),
        ([tools.get('lfs', 'lfs'), 'df', '-h', path], 'Lustre capacity'),
        ([tools.get('lfs', 'lfs'), 'getstripe', path], 'Lustre striping'),
    ]
    raw, unavailable, failures = [], [], []
    for cmd, label in commands:
        rr = ctx.run(cmd, timeout=cfg.get('timeout_s', 1800))
        raw.append(f'$ {" ".join(cmd)}\n{rr.stdout}{rr.stderr}')
        if rr.skipped:
            return Result('storage', 'SKIP', 'dry-run', _raw='\n'.join(raw))
        if rr.returncode == 127:
            unavailable.append(label)
        elif rr.returncode:
            # xfs_info/lfs are filesystem-specific; absence is informational,
            # while df failure means the configured path is unusable.
            (failures if label == 'filesystem usage' else unavailable).append(label)
    if cfg.get('benchmark', False):
        benchmark_file = cfg.get('benchmark_file')
        if not benchmark_file:
            unavailable.append('fio benchmark_file')
        else:
            fio = [tools.get('fio', 'fio'), '--name=gputest-read', '--filename=' + benchmark_file,
                   '--rw=read', '--readonly', '--direct=1', '--group_reporting']
            rr = ctx.run(fio, timeout=cfg.get('timeout_s', 1800))
            raw.append(f'$ {" ".join(fio)}\n{rr.stdout}{rr.stderr}')
            if rr.returncode == 127:
                unavailable.append('fio')
            elif rr.returncode:
                failures.append('fio benchmark')
    metrics = {'path': path, 'unavailable': unavailable, 'failures': failures,
               'benchmark': bool(cfg.get('benchmark', False))}
    if failures:
        status, message = 'FAIL', 'storage commands failed: ' + ', '.join(failures)
    elif unavailable:
        status, message = 'WARN', 'storage inventory incomplete: ' + ', '.join(unavailable)
    else:
        status, message = 'PASS', 'filesystem inventory collected'
    return Result('storage', status, message, metrics, _raw='\n'.join(raw))


@check('dcgmi', category='diagnostics')
def dcgmi(ctx: RunContext) -> Result:
    """Run level-selected DCGM JSON diagnostics, retaining individual results."""
    cfg = ctx.config['dcgmi']
    selected_level = ctx.config.get('_level', 'extended')
    level = cfg['diag_levels'].get(selected_level)
    if level is None:
        level = cfg['diag_levels'][selected_level.rsplit('_', 1)[-1]]
    rr = ctx.run([ctx.config['tools']['dcgmi'], 'diag', '-r', str(level), '-j'],
                 timeout=cfg['timeout_s'], mock_fixture=f'dcgmi_r{level}.txt')
    problem = _command_problem('dcgmi', rr)
    if problem and problem.status == 'SKIP':
        return problem
    parsed = parsers.parse_dcgmi_json(rr.stdout)
    tests = parsed['tests']
    metrics = {'level': level, 'tests': tests, 'test_count': len(tests)}
    metrics.update({s.lower(): sum(t['result'] == s for t in tests)
                    for s in ('PASS', 'WARN', 'FAIL', 'SKIP')})
    status = 'FAIL' if problem else parsed['status']
    message = (problem.message if problem else parsed.get('runtime_error')) or (
        f"level {level}: {metrics['pass']} passed, {metrics['warn']} warned, "
        f"{metrics['fail']} failed, {metrics['skip']} skipped")
    return Result('dcgmi', status, message, metrics, _raw=rr.stdout + rr.stderr)


def _version_lt(v1: str, v2: str) -> bool:
    import re
    from itertools import zip_longest

    versions = list(zip_longest(re.findall(r'\d+', v1), re.findall(r'\d+', v2), fillvalue='0'))
    return tuple(int(a) for a, _ in versions) < tuple(int(b) for _, b in versions)
