"""Reports, threshold provenance and known-good performance snapshots."""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import sys
import tempfile
import textwrap
from pathlib import Path

STATUS_COLORS = {'PASS': '32', 'WARN': '33', 'FAIL': '31', 'SKIP': '90'}


def annotate(result, ctx):
    """Keep provenance next to the limits actually configured for each check."""
    cfg, name = ctx.config, result.name
    thresholds = result.thresholds

    def add(metric, value, rule, path, source='config default'):
        if value is not None:
            thresholds.append({'metric': metric, 'value': value, 'rule': rule,
                               'source': source, 'reference': path})

    if name == 'nvidia_smi':
        for metric, rule in [('gpu_count', 'expected'), ('gpu_count_min', '>='),
                             ('driver_min', '>='), ('mem_mib_per_gpu', 'expected'),
                             ('memory_tolerance_mib', '+/-')]:
            add(metric, ctx.sku_config().get(metric), rule, f'skus.{ctx.sku}.{metric}')
    elif name == 'numa_topology':
        add('CPU + memory NUMA nodes', ctx.sku_config()['numa_cpu_nodes_min'], '>=',
            f'skus.{ctx.sku}.numa_cpu_nodes_min')
    elif name in ('rdma_iface', 'rdma_link', 'gpu_topology'):
        net = ctx.network_config()
        count = len(net['vf_rails']) if ctx.network_mode == 'multiplanar' else net['expected_active_hcas']
        add('active RDMA devices / topology NICs', count, '>=', f'network.{ctx.network_mode}')
        if name == 'gpu_topology':
            add('topology GPUs', ctx.sku_config()['gpu_count'], '==', f'skus.{ctx.sku}.gpu_count')
    elif name == 'network_mode':
        add('IMDS planes', cfg['network']['expected_planes'][ctx.network_mode], '==',
            f'network.expected_planes.{ctx.network_mode}')
    elif name == 'gpu_burn':
        add('per-GPU throughput deviation (%)', cfg[name]['perf_deviation_threshold_pct'], '<=',
            'gpu_burn.perf_deviation_threshold_pct')
    elif name == 'nvbandwidth':
        for metric, value in cfg[name]['tests'].get(ctx.sku, {}).get('thresholds', {}).items():
            add(metric + ' SUM (GB/s)', value, '>=', f'nvbandwidth.tests.{ctx.sku}.thresholds.{metric}')
    elif name == 'babelstream':
        for metric, value in cfg[name]['thresholds'][ctx.sku].items():
            add(metric, value, '>=', f'babelstream.thresholds.{ctx.sku}.{metric}')
    elif name in ('rdma_perf', 'rdma_bw', 'rdma_lat', 'rdma_read', 'rdma_send', 'gdr_perf'):
        section = 'ipv6' if cfg.get('_ip_family') == 'ipv6' else ctx.network_mode
        mode = cfg['rdma_perf'][section]
        for metric, rule in [('bw_min_gbps', '>='), ('lat_max_us', '<=')]:
            if (name == 'rdma_bw' and metric.startswith('lat')) or (name == 'rdma_lat' and metric.startswith('bw')):
                continue
            add(metric, mode[metric], rule, f'rdma_perf.{section}.{metric}',
                mode.get('threshold_source', 'config default'))
    elif name.startswith('nccl_single_'):
        key = 'local_threshold_gbs' if name == 'nccl_single_allreduce' else 'local_alltoall_threshold_gbs'
        path = f'nccl.{key}'
        if result.metrics.get('gpu_count'):
            limits_key = ('local_thresholds_gbs' if name == 'nccl_single_allreduce'
                          else 'local_alltoall_thresholds_gbs')
            sku_limits = cfg['nccl'].get(limits_key, {}).get(ctx.sku, {})
            gpu_count = result.metrics['gpu_count']
            if gpu_count in sku_limits or str(gpu_count) in sku_limits:
                path = f'nccl.{limits_key}.{ctx.sku}.{gpu_count}'
        add('largest-size in-place busbw (GB/s)', result.metrics.get('threshold_gbs'), '>=', path)
    elif name.startswith(('nccl_', 'ipv6_nccl_')):
        value = result.metrics.get('busbw_min_gbs')
        source = 'PDF example' if 'example reference' in result.metrics.get('threshold_source', '') else 'config default'
        add('largest-size busbw (GB/s), both placements', value, '>=',
            f'nccl.{"ipv6" if cfg.get("_ip_family") == "ipv6" else ctx.network_mode}', source)
    if result.status in ('FAIL', 'WARN'):
        hints = cfg['troubleshooting']
        result.hints = list(dict.fromkeys(result.hints + hints.get(name, hints['default'])))


def performance_values(name, metrics):
    """Explicit performance metrics; avoid baselining temperatures or error counts."""
    if 'hosts' in metrics:
        return {f'host{i}/{key}': value for i, host in enumerate(metrics['hosts'].values())
                for key, value in performance_values(name, host).items()}
    if name in ('gpu_burn', 'gpu_fryer'):
        return {f'gpu{g["gpu_id"]}/gflops': g['gflops'] for g in metrics.get('per_gpu', [])}
    if name == 'nvbandwidth':
        return {k: v for k, v in metrics.items() if k.endswith('_sum_gbs')}
    if name == 'babelstream':
        return {f'gpu{gpu}/{bench}_gbs': values[0]
                for gpu, benches in metrics.get('per_gpu', {}).items()
                for bench, values in benches.items() if len(values) == 1}
    if name in ('rdma_perf', 'rdma_bw', 'rdma_lat', 'rdma_read', 'rdma_send', 'gdr_perf', 'ipv6_rdma_perf'):
        return {f'{r["server_device"]}/{key}': r[key] for r in metrics.get('rails', [])
                for key in ('bw_gbps', 'lat_us') if r.get(key) is not None}
    if name.startswith(('nccl_', 'ipv6_nccl_')) and metrics.get('largest'):
        return {label: metrics['largest'][label]['busbw'] for label in ('in_place', 'out_of_place')}
    return {}


def _signature(ctx, result):
    """Reject different workloads even when the check names/scale are identical."""
    section = 'rdma_perf' if result.name.startswith('rdma_') or result.name in ('gdr_perf', 'ipv6_rdma_perf') else (
        'nccl' if result.name.startswith('nccl_') or result.name.startswith('ipv6_nccl_') else result.name)
    options = dict(ctx.config.get(section, {}))
    # Include all workload options and limits, excluding build locations and reference data.
    for key in ('repository', 'source_dir', 'build_if_missing', 'build_timeout_s',
                'baseline_threshold_pct', 'baseline_tolerance_pct'):
        options.pop(key, None)
    if result.name in ('gpu_burn', 'gpu_fryer'):
        options['effective_duration_s'] = ctx.burn_duration_s(result.name)
    scale = len(result.metrics.get('nodes', ctx.nodes)) or 1
    identity = {'sku': ctx.sku, 'mode': ctx.network_mode, 'ip_family': ctx.config.get('_ip_family', 'ipv4'), 'scale': scale,
                'gpu_count': ctx.sku_config()['gpu_count'], 'level': ctx.config.get('_level'),
                'options': options, 'mock': ctx.mock}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(), scale


def apply_baseline(results, ctx):
    """Save atomically only after the run is known-good; compare all selected checks."""
    from gputest.core import Result

    if not ctx.baseline or ctx.dry_run:
        return
    path = Path(ctx.baseline_file)
    try:
        data = json.loads(path.read_text()) if path.exists() else {'version': 1, 'records': {}}
        if data.get('version') != 1 or not isinstance(data.get('records'), dict):
            raise ValueError('unsupported baseline format; save a new known-good baseline')
        records = data['records']
        observations = {}
        for result in results:
            signature, scale = _signature(ctx, result)
            key = f'{ctx.sku}/{ctx.network_mode}/{result.name}/{scale}'
            values = performance_values(result.name, result.metrics)
            observations[key] = {'signature': signature, 'values': values,
                                 'status': 'PASS' if result.status == 'WARN' and result.metrics.get('uncalibrated')
                                 else result.status}
        if ctx.baseline == 'save':
            bad = [r.name for r in results if r.status == 'FAIL' or
                   (r.status == 'WARN' and not r.metrics.get('uncalibrated')) or
                   (r.status == 'SKIP' and not (r.message.startswith('not applicable') or
                                               r.message.startswith('requires >=2')))]
            if bad or not any(o['values'] for o in observations.values()):
                raise ValueError(f'baseline not saved: run is not known-good ({bad or "no performance data"})')
            if any(not isinstance(v, (float, int)) or not math.isfinite(v) or v <= 0
                   for o in observations.values() for v in o['values'].values()):
                raise ValueError('baseline not saved: invalid performance data')
            records.update(observations)
            data['last_saved_run'] = {'sku': ctx.sku, 'network_mode': ctx.network_mode,
                                      'level': ctx.config.get('_level'), 'mock': ctx.mock,
                                      'results_dir': str(ctx.results_dir.resolve())}
            data['saved_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()  # noqa: UP017 (Python 3.10)
            temporary = path.with_suffix(path.suffix + '.tmp')
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')
            temporary.replace(path)
            results.append(Result('baseline', 'PASS', f'known-good baseline saved to {path}'))
            return
        for result, (key, observation) in zip(results, observations.items()):
            if result.status == 'SKIP' and result.message.startswith(('not applicable', 'requires >=2')):
                continue
            reference = records.get(key)
            if (not reference or reference.get('signature') != observation['signature']
                    or set(reference.get('values', {})) != set(observation['values'])):
                result.status = 'FAIL'
                result.message += '; baseline missing or incompatible workload'
                continue
            tolerance = ctx.config['baseline']['tolerance_pct_by_check'].get(
                result.name, ctx.config['baseline']['tolerance_pct'])
            if not 0 <= tolerance < 100:
                raise ValueError('baseline tolerance must be in [0, 100)')
            regressions = []
            for metric, value in observation['values'].items():
                old = reference['values'][metric]
                if not isinstance(old, (int, float)) or not math.isfinite(old) or old <= 0:
                    raise ValueError('invalid baseline performance data')
                lower = metric.endswith('/lat_us')
                limit = old * (1 + tolerance / 100 if lower else 1 - tolerance / 100)
                result.thresholds.append({'metric': metric, 'value': limit,
                                          'rule': '<=' if lower else '>=', 'source': 'baseline',
                                          'reference': f'{path}:{key}', 'baseline_value': old})
                if not isinstance(value, (int, float)) or not math.isfinite(value) or (
                        value > limit if lower else value < limit):
                    regressions.append(metric)
            if regressions:
                result.status = 'FAIL'
            elif result.status == 'WARN' and result.metrics.get('uncalibrated'):
                result.status = 'PASS'
                result.metrics['threshold_source'] = 'baseline'
                result.metrics['uncalibrated'] = False
                result.hints = []
                result.message = result.message.replace('threshold unset; calibrate baseline',
                    'using saved baseline').replace('thresholds unset', 'thresholds supplied by baseline')
            elif result.status == 'WARN' and reference.get('status') == 'PASS':
                result.status = 'FAIL'
                result.message += '; status regressed from PASS'
            result.message += (f'; baseline comparison: {regressions or "no performance regression"}'
                               if observation['values'] else '; baseline status checked')
        results.append(Result('baseline', 'FAIL' if any(r.status == 'FAIL' for r in results) else 'PASS',
                              f'compared with {path}'))
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        results.append(Result('baseline', 'FAIL', str(exc)))


def print_summary(results):
    for result in results:
        text = f'[{result.status}] {result.name:<24} {textwrap.shorten(result.message, width=150)}'
        print(f'\033[{STATUS_COLORS[result.status]}m{text}\033[0m'
              if sys.stdout.isatty() else text)
    print(' | '.join(f'{sum(r.status == s for r in results)} {s}' for s in STATUS_COLORS))


def collect_environment(ctx, results):
    """Record per-node facts and only the inventory checks selected for this run."""
    from gputest import parsers

    tools = ctx.config['tools']
    commands = {
        'os': ([tools['cat'], '/etc/os-release'], 'oca_os_release.txt'),
        'kernel': ([tools.get('uname', 'uname'), '-srmo'], 'environment_uname.txt'),
        'cpu': ([tools['lscpu']], 'lscpu_gb300.txt'),
        'memory': ([tools['free'], '-b'], 'free_gb300.txt'),
        'interfaces': ([tools.get('ip', 'ip'), '-j', 'link', 'show'], 'environment_interfaces.json'),
    }
    inventory_checks = ('nvidia_smi', 'software_versions', 'numa_topology', 'cpu_inventory',
                        'memory_inventory', 'bom_nic_inventory', 'local_storage', 'rdma_iface',
                        'rdma_link', 'gpu_topology', 'network_mode')
    selected = {result.name: result for result in results if result.name in inventory_checks}
    nodes = {}
    for node in ctx.nodes or ['localhost']:
        system = {}
        for name, (cmd, fixture) in commands.items():
            rr = ctx.run(cmd, node=node if ctx.nodes else None, timeout=30, mock_fixture=fixture)
            if rr.skipped:
                system[name] = {'status': 'not collected', 'reason': 'dry-run'}
            elif rr.returncode:
                system[name] = {'status': 'unavailable', 'reason': (rr.stderr.strip() or
                                f'command exited {rr.returncode}')[:500]}
            else:
                if name == 'os':
                    value = parsers.parse_os_release(rr.stdout)
                elif name == 'cpu':
                    cpu = parsers.parse_lscpu(rr.stdout)
                    value = {'model': cpu['fields'].get('model_name'), 'architecture': cpu['fields'].get('architecture'),
                             'logical_cpus': cpu['cpus'], 'sockets': cpu['sockets'],
                             'cores_per_socket': cpu['cores_per_socket']}
                elif name == 'memory':
                    value = {'total_bytes': parsers.parse_free_bytes(rr.stdout)}
                elif name == 'interfaces':
                    try:
                        links = json.loads(rr.stdout or '[]')
                    except (TypeError, ValueError):
                        links = []
                    value = [link.get('ifname') for link in links
                             if link.get('ifname') and link.get('ifname') != 'lo']
                else:
                    value = rr.stdout.strip()
                system[name] = {'status': 'collected', 'value': value} if value and (
                    not isinstance(value, dict) or any(v is not None for v in value.values())) else {
                        'status': 'unavailable', 'reason': 'no recognizable output'}
        interface_entry = system.get('interfaces', {})
        interface_names = interface_entry.get('value', []) if interface_entry.get('status') == 'collected' else []
        nic_firmware = []
        for interface in interface_names:
            rr = ctx.run([tools['ethtool'], '-i', interface], node=node if ctx.nodes else None,
                         timeout=30, mock_fixture='ethtool_info.txt')
            if rr.returncode == 0:
                nic_firmware.append({'interface': interface, **parsers.parse_ethtool_info(rr.stdout)})
        system['nic_firmware'] = ({'status': 'collected', 'value': nic_firmware}
                                  if nic_firmware else {'status': 'unavailable', 'reason': 'NIC firmware unavailable'})
        # Package-manager version is informational; it may differ from the library loaded by a job.
        version_attempts = [([tools['dpkg_query'], '-W', '-f=${Version}', 'libnccl2'], 'environment_nccl.txt'),
                            ([tools['rpm'], '-q', '--qf', '%{VERSION}-%{RELEASE}', 'libnccl'], 'environment_nccl.txt')]
        errors = []
        for cmd, fixture in version_attempts:
            rr = ctx.run(cmd, node=node if ctx.nodes else None, timeout=30, mock_fixture=fixture)
            if rr.skipped:
                system['nccl_package'] = {'status': 'not collected', 'reason': 'dry-run'}
                break
            if rr.returncode == 0 and rr.stdout.strip():
                system['nccl_package'] = {'status': 'collected', 'value': rr.stdout.strip()}
                break
            errors.append((rr.stderr.strip() or f'{cmd[0]} exited {rr.returncode}')[:200])
        else:
            system['nccl_package'] = {'status': 'unavailable', 'reason': '; '.join(errors)}
        checks = {}
        for name, result in selected.items():
            host_metrics = result.metrics.get('hosts')
            metrics = host_metrics.get(node, {}) if isinstance(host_metrics, dict) else (
                result.metrics if len(ctx.nodes) <= 1 else {})
            checks[name] = {'status': result.status, 'summary': result.message, 'metrics': metrics}
        nodes[node] = {'system': system, 'checks': checks}
    return {'version': 1, 'level': ctx.config.get('_level'),
            'not_reported': [name for name in inventory_checks if name not in selected], 'nodes': nodes}


def report_path(out_dir, extension):
    """Return the directory-labelled report path for a CLI or controller run."""
    out_dir = Path(out_dir).resolve()
    directory = out_dir.name
    # Controller jobs store their output one level below the UUID directory.
    if directory == 'output' and len(out_dir.parent.name) == 32 and all(
            c in '0123456789abcdef' for c in out_dir.parent.name):
        directory = out_dir.parent.name
    return out_dir / f'results-{directory}.{extension}'


def existing_report_path(out_dir, extension):
    """Prefer the current name, but allow reports produced by older versions."""
    path = report_path(out_dir, extension)
    return path if path.is_file() else Path(out_dir) / f'results.{extension}'


def report_commands(result):
    """Return unique recorded command headers for reproducibility in reports.

    Stress checks sample telemetry repeatedly during a workload, so their
    command files can contain the same ``nvidia-smi`` invocation many times.
    Keep the first occurrence and retain the original ``command_outputs`` list
    for callers that need the complete raw provenance.
    """
    commands = []
    seen = set()
    for entry in result.command_outputs:
        if not isinstance(entry, str) or not entry.startswith('# cmd: '):
            continue
        command = entry.split('\n', 1)[0]
        if command not in seen:
            seen.add(command)
            commands.append(command)
    return commands


def report_check_data(result):
    data = {k: v for k, v in vars(result).items() if not k.startswith('_')}
    # Keep a reproducible command list for every check, including checks that
    # were skipped before execution (an empty list is meaningful in the report).
    data['command_outputs'] = report_commands(result)
    return data


def write_json(results, run_meta, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    content = json.dumps({**run_meta, 'checks': [
        report_check_data(r) for r in results]}, indent=2,
        allow_nan=False) + '\n'
    path = report_path(out_dir, 'json')
    path.write_text(content)
    return path


def _cell(value):
    text = json.dumps(value, sort_keys=True) if isinstance(value, (dict, list)) else str(value)
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('\n', '<br>')


def node_result_groups(result):
    """Group per-node diagnostics with identical content for compact reports."""
    hosts = (result.metrics or {}).get('host_results')
    if not isinstance(hosts, dict):
        return []
    groups = {}
    for node, payload in hosts.items():
        payload = payload if isinstance(payload, dict) else {}
        key = json.dumps({k: payload.get(k) for k in ('status', 'message', 'metrics', 'thresholds', 'hints')},
                         sort_keys=True, ensure_ascii=True, default=str)
        groups.setdefault(key, {'nodes': [], 'payload': payload})['nodes'].append(node)
    return list(groups.values())

def compact_result_message(result):
    """Return a short summary suitable for list/table views."""
    groups = node_result_groups(result)
    if not groups:
        return result.message
    total = len((result.metrics or {}).get('host_results', {}))
    parts = [f"{len(group['nodes'])} node(s): {group['payload'].get('message', '')}" for group in groups]
    return f"{total} nodes; " + '; '.join(parts)

def write_markdown(results, run_meta, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [f'# gputest run — {run_meta.get("run_id", "")}', '']
    lines += [f'- **{key}**: {_cell(value)}' for key, value in run_meta.items() if key != 'environment']
    environment = run_meta.get('environment', {})
    if environment.get('nodes'):
        lines += ['', '## Test environment', '',
                  'Inventory checks not reported: ' + _cell(', '.join(environment.get('not_reported', [])) or 'none'),
                  '', '| Node | Source | Status | Details |', '|---|---|---|---|']
        for node, data in environment['nodes'].items():
            for source, entry in data.get('system', {}).items():
                lines.append('| ' + ' | '.join(_cell(v) for v in (node, source, entry['status'],
                             entry.get('value', entry.get('reason', '')))) + ' |')
            for source, entry in data.get('checks', {}).items():
                lines.append('| ' + ' | '.join(_cell(v) for v in (node, source, entry['status'],
                             entry.get('metrics') or entry.get('summary', ''))) + ' |')
    lines += ['', '| Check | Status | Summary | Threshold sources |', '|---|---|---|---|']
    for r in results:
        sources = ', '.join(dict.fromkeys(t['source'] for t in r.thresholds)) or 'No numeric threshold'
        lines.append(f'| {_cell(r.name)} | {r.status} | {_cell(compact_result_message(r))} | {sources} |')
    for r in results:
        lines += ['', f'## {r.name} — {r.status}', '']
        groups = node_result_groups(r)
        if groups:
            lines += [f'Per-node results ({len(groups)} unique outcome groups across {len((r.metrics or {}).get("host_results", {}))} nodes):', '',
                      '| Nodes | Status | Summary |', '|---|---|---|']
            for group in groups:
                payload = group['payload']
                lines.append('| ' + ' | '.join(_cell(v) for v in (', '.join(group['nodes']), payload.get('status', ''), payload.get('message', ''))) + ' |')
            lines += ['', 'Details below are shown once per unique outcome group.', '']
            detail_payloads = [group['payload'] for group in groups]
        else:
            lines += [r.message, '']
            detail_payloads = [None]
        if r.thresholds:
            lines += ['| Host | Metric | Rule | Value | Source | Reference |', '|---|---|---|---|---|---|']
            for t in r.thresholds:
                lines.append('| ' + _cell(t.get('host', 'all')) + ' | ' + ' | '.join(_cell(t[k]) for k in
                             ('metric', 'rule', 'value', 'source', 'reference')) + ' |')
            lines.append('')
        if r.hints:
            lines += ['Troubleshooting:', ''] + [f'- {hint}' for hint in r.hints] + ['']
        if groups:
            for index, payload in enumerate(detail_payloads, 1):
                lines += [f'### Outcome group {index}: {", ".join(groups[index - 1]["nodes"])}', '']
                if payload.get('metrics'):
                    lines += ['| Metric | Value |', '|---|---|']
                    lines += [f'| {_cell(k)} | {_cell(v)} |' for k, v in payload['metrics'].items()]
                    lines.append('')
        elif r.metrics:
            lines += ['| Metric | Value |', '|---|---|']
            lines += [f'| {_cell(k)} | {_cell(v)} |' for k, v in r.metrics.items()]
            lines.append('')
        commands = report_commands(r)
        command_lines = [c.replace('````', '` ` ` `') for c in commands]
        if not command_lines:
            command_lines = ['No command was recorded (the check may have been skipped or stopped before execution).']
        lines += ['Commands run:', '', '````text', *command_lines, '````', '']
        if r.raw_output_file:
            raw_path = Path(r.raw_output_file).resolve()
            lines += [f'Raw output: [{raw_path.name}]({os.path.relpath(raw_path, out_dir.resolve())})', '']
            if raw_path.exists():
                raw = raw_path.read_text()
                lines += ['````text', raw[:4000].replace('````', '` ` ` `'),
                          '...(truncated; see raw file)' if len(raw) > 4000 else '', '````', '']
    payload = {'version': 1, 'meta': run_meta, 'checks': []}
    for result in results:
        check = report_check_data(result)
        raw_path = Path(result.raw_output_file) if result.raw_output_file else None
        check['raw_output'] = result._raw or (raw_path.read_text(errors='replace')
                                               if raw_path and raw_path.is_file() else '')
        payload['checks'].append(check)
    # A JSON code block keeps the Markdown readable and permits offline import.
    lines += ['', '## Machine-readable report', '', '```json',
              json.dumps(payload, ensure_ascii=True, allow_nan=False).replace('`', '\\u0060'), '```']
    path = report_path(out_dir, 'md')
    path.write_text('\n'.join(lines) + '\n')
    return path


def _pdf_escape(value):
    """Return printable PDF text for the small built-in report writer."""
    text = str(value).replace('\r', ' ').replace('\n', ' ')
    # The built-in Helvetica font is deliberately used so PDF export remains
    # dependency-free. Keep non-Latin values readable as replacement boxes.
    text = text.encode('latin-1', 'replace').decode('latin-1')
    return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


def _pdf_document(lines, out_path):
    """Write a simple paginated, text-only PDF without third-party packages."""
    width, height = 595, 842  # A4 points
    per_page = 48
    printable = []
    for line in lines:
        chunks = textwrap.wrap(str(line), width=112, break_long_words=True,
                               break_on_hyphens=False) or ['']
        printable.extend(chunks)
    pages = [printable[i:i + per_page] for i in range(0, len(printable), per_page)] or [[]]
    objects = []
    objects.append('<< /Type /Catalog /Pages 2 0 R >>')
    page_ids = []
    next_id = 3 + len(pages) * 2
    font_id = next_id
    objects.append('')  # pages object, filled after page IDs are known
    for page in pages:
        content = ['BT', '/F1 9 Tf', '45 805 Td', '12 TL']
        for line in page:
            content.append(f'({_pdf_escape(line)}) Tj T*')
        content.append('ET')
        stream = '\n'.join(content).encode('latin-1', 'replace')
        content_id = len(objects) + 1
        objects.append(f'<< /Length {len(stream)} >>\nstream\n{stream.decode("latin-1")}\nendstream')
        page_id = len(objects) + 1
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] '
                       f'/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>')
        page_ids.append(page_id)
    objects[1] = f'<< /Type /Pages /Kids [{" ".join(f"{i} 0 R" for i in page_ids)}] /Count {len(page_ids)} >>'
    objects.append('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    data = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f'{number} 0 obj\n'.encode())
        data.extend(obj.encode('latin-1', 'replace'))
        data.extend(b'\nendobj\n')
    xref = len(data)
    data.extend(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    data.extend(''.join(f'{offset:010d} 00000 n \n' for offset in offsets[1:]).encode())
    data.extend(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    out_path.write_bytes(data)


def write_pdf(results, run_meta, out_dir):
    """Write a readable PDF counterpart to results.md using only stdlib."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [f'gputest run - {run_meta.get("run_id", "")}', '']
    lines.extend(f'{key}: {value}' for key, value in run_meta.items() if key != 'environment')
    lines += ['', 'CHECK RESULTS']
    for result in results:
        lines += [f'[{result.status}] {result.name}: {result.message}']
        if result.metrics:
            for key, value in result.metrics.items():
                lines.append(f'  metric {key}: {json.dumps(value, sort_keys=True)}')
        if result.thresholds:
            for threshold in result.thresholds:
                lines.append(f'  threshold {threshold.get("metric")}: {threshold.get("rule")} '
                             f'{threshold.get("value")} ({threshold.get("source")})')
        if result.name in ('gpu_fryer', 'gpu_burn'):
            lines.extend('  command: ' + command.removeprefix('# cmd: ')
                         for command in report_commands(result))
        lines.append('')
    path = report_path(out_dir, 'pdf')
    _pdf_document(lines, path)
    return path


def comparison_pdf(runs):
    """Return PDF bytes comparing the concrete check content of saved runs."""
    maps = [dict((c.get('name'), c) for c in run.get('checks', [])) for run in runs]
    names = [run.get('title') or run.get('run_id', '') for run in runs]
    checks = sorted(set().union(*(set(mapping) for mapping in maps)))
    lines = ['gputest run comparison', '']
    lines.append('Runs: ' + ' | '.join(names))
    for name in checks:
        lines += ['', f'CHECK: {name}']
        for label, mapping in zip(names, maps):
            check = mapping.get(name)
            if not check:
                lines.append(f'{label}: not present')
                continue
            lines.append(f'{label}: [{check.get("status", "")}] {check.get("message", "")}')
            for key, value in (check.get('metrics') or {}).items():
                lines.append(f'  metric {key}: {json.dumps(value, sort_keys=True)}')
            for threshold in check.get('thresholds') or []:
                lines.append(f'  threshold {threshold.get("metric")}: {threshold.get("rule")} '
                             f'{threshold.get("value")} ({threshold.get("source")})')
    with tempfile.NamedTemporaryFile(prefix='gputest-comparison-', suffix='.pdf') as output:
        _pdf_document(lines, Path(output.name))
        return Path(output.name).read_bytes()
