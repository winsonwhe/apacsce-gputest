"""Pure parsing functions: text in, dict out. No I/O, no side effects."""

from __future__ import annotations

import json
import math
import re


def parse_clock_event_reasons(text: str) -> dict:
    """Parse active NVML clock-event masks from nvidia-smi CSV.

    Hardware slowdown (0x8), thermal slowdown (0x40), and power brake
    (0x80): https://docs.nvidia.com/deploy/nvml-api/group__nvmlClocksEventReasons.html
    Other bits are retained but do not indicate these hardware conditions.
    """
    rows, invalid = {}, []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split(',', 1)]
        if len(parts) != 2 or not parts[0].isdigit() or not re.fullmatch(r'0[xX][0-9a-fA-F]+', parts[1]):
            invalid.append(line.strip())
            continue
        mask = int(parts[1], 16)
        rows[parts[0]] = {'mask': parts[1], 'hardware_mask': hex(mask & 0xc8)}
    return {'gpus': rows, 'invalid_rows': invalid}


def parse_xid_events(text: str) -> list[dict]:
    """Parse NVIDIA Xid events from kernel/journal output."""
    events = []
    for line in text.splitlines():
        m = re.search(r'NVRM:\s+Xid\s+\([^)]*\):\s+(\d+)', line)
        if not m:
            m = re.search(r'NVRM:\s+Xid\s+\([^)]*\).*?\bXid\s+(\d+)', line)
        if m:
            events.append({'code': int(m[1]), 'line': line.strip()})
    return events


def parse_nvidia_smi_key_value(text: str) -> dict:
    """Parse ``nvidia-smi -q`` indented ``Key : value`` fields."""
    result = {}
    for line in text.splitlines():
        m = re.match(r'\s*([^:]+?)\s*:\s*(.*?)\s*$', line)
        if m:
            key = re.sub(r'[^a-z0-9]+', '_', m[1].strip().lower()).strip('_')
            result.setdefault(key, []).append(m[2])
    return result


def parse_pcie_link(text: str) -> dict:
    """Parse PCIe link generation/width and AER counters from nvidia-smi output."""
    result = {'links': [], 'aer': {}}
    lines = text.splitlines()
    # Full nvidia-smi queries include ECC counters outside the PCI sections.
    has_pci_section = any(line.strip() == 'PCI' for line in lines)
    pci_indent = None
    for line in lines:
        if has_pci_section:
            indent = len(line) - len(line.lstrip())
            if line.strip() == 'PCI':
                pci_indent = indent
                continue
            if line.strip() and pci_indent is not None and indent <= pci_indent:
                pci_indent = None
            if pci_indent is None:
                continue
        low = line.lower()
        m = re.search(r'current\s+link\s+(?:gen|generation)\s*:\s*(\S+)', low)
        if m:
            result['links'].append({'generation': m[1]})
        m = re.search(r'current\s+link\s+width\s*:\s*(\S+)', low)
        if m and result['links']:
            result['links'][-1]['width'] = m[1]
        m = re.search(r'(?:aer|correctable|uncorrectable)[^:]*:\s*(\d+)', low)
        if m:
            key = re.sub(r'[^a-z0-9]+', '_', low.split(':', 1)[0]).strip('_')
            result['aer'][key] = int(m[1])
    return result


def parse_nvlink_status(text: str) -> dict:
    """Parse nvidia-smi nvlink -s state and error counters."""
    links = re.findall(r'Link\s+(\d+)\s*:\s*(\w+)', text, re.IGNORECASE)
    errors = {}
    for m in re.finditer(r'(?:link\s*)?(\d+)[^\n]*(?:error|errors)\s*[:=]\s*(\d+)', text, re.IGNORECASE):
        errors[m[1]] = int(m[2])
    return {'links': [{'index': int(i), 'state': s.upper()} for i, s in links],
            'active_count': sum(s.upper() in ('UP', 'ACTIVE') for _, s in links),
            'errors': errors}


def parse_version_lines(text: str) -> dict:
    """Parse simple ``component: version`` inventory output."""
    result = {}
    for line in text.splitlines():
        if ':' in line:
            key, value = line.split(':', 1)
            if key.strip() and value.strip():
                result[key.strip().lower().replace(' ', '_')] = value.strip()
    return result


def parse_nvidia_smi_csv(text: str) -> list[dict]:
    """
    Parse output of:
      nvidia-smi --query-gpu=index,name,driver_version,memory.total,ecc.mode.current
                 --format=csv,noheader,nounits

    Returns a list of dicts, one per GPU. Memory total is in MiB (integer).
    """
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        try:
            mem_mib = int(parts[3])
        except ValueError:
            mem_mib = None
        rows.append({
            "index": parts[0],
            "name": parts[1],
            "driver_version": parts[2],
            "memory_total_mib": mem_mib,
            "ecc_mode": parts[4],
        })
    return rows


def parse_rdma_link(text: str) -> list[dict]:
    """
    Parse output of `rdma link`.

    Each active line looks like:
      link mlx5_0/1 state ACTIVE physical_state LINK_UP netdev rdma0

    Returns only links where state==ACTIVE and physical_state==LINK_UP.
    """
    active = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.search(r"link\s+(\S+)\s+state\s+(\S+)\s+physical_state\s+(\S+)", line)
        if not m:
            continue
        hca_port, state, phys_state = m.group(1), m.group(2), m.group(3)
        hca = hca_port.split("/")[0]
        if state == "ACTIVE" and phys_state == "LINK_UP":
            netdev_m = re.search(r"netdev\s+(\S+)", line)
            active.append({
                "hca": hca,
                "port": hca_port,
                "state": state,
                "physical_state": phys_state,
                "netdev": netdev_m.group(1) if netdev_m else None,
            })
    return active


def parse_numactl_hardware(text: str) -> list[dict]:
    """
    Parse output of `numactl --hardware`.

    Returns a list of dicts, one per NUMA node:
      {"node": int, "cpus": list[int], "mem_mb": int}

    Only nodes with at least one CPU *and* non-zero memory are considered
    "real" compute nodes; zero-memory nodes (GPU NUMA nodes) are returned
    with mem_mb=0.
    """
    nodes: dict[int, dict] = {}

    for line in text.splitlines():
        line = line.strip()

        # "node 0 cpus: 0 1 2 ..."
        m = re.match(r"node\s+(\d+)\s+cpus:\s*(.*)", line)
        if m:
            nid = int(m.group(1))
            cpus = [int(x) for x in m.group(2).split() if x.isdigit()]
            nodes.setdefault(nid, {"node": nid, "cpus": [], "mem_mb": 0})
            nodes[nid]["cpus"] = cpus
            continue

        # "node 0 size: 979968 MB"
        m = re.match(r"node\s+(\d+)\s+size:\s*(\d+)\s+MB", line)
        if m:
            nid = int(m.group(1))
            nodes.setdefault(nid, {"node": nid, "cpus": [], "mem_mb": 0})
            nodes[nid]["mem_mb"] = int(m.group(2))

    return sorted(nodes.values(), key=lambda n: n["node"])


def parse_lscpu(text: str) -> dict:
    """Parse key/value fields emitted by ``lscpu``."""
    fields = {}
    for line in text.splitlines():
        if ':' in line:
            key, value = line.split(':', 1)
            fields[key.strip().lower().replace(' ', '_')] = value.strip()
    def integer(key):
        match = re.search(r'\d+', fields.get(key, ''))
        return int(match[0]) if match else None
    return {'fields': fields, 'sockets': integer('socket(s)'),
            'cpus': integer('cpu(s)'), 'cores_per_socket': integer('core(s)_per_socket')}


def parse_free_bytes(text: str) -> int | None:
    """Parse total memory bytes from ``free -b``."""
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0].lower() in ('mem:', 'memory:') and len(parts) >= 2:
            try:
                return int(parts[1])
            except ValueError:
                return None
    return None


def parse_pci_devices(text: str) -> list[str]:
    """Return normalized device descriptions from ``lspci`` output."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_pci_link_capabilities(text: str) -> list[dict]:
    """Parse PCIe link capability/status blocks from ``lspci -D -vv``."""
    speed_to_gen = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5, 64.0: 6}
    records, current = [], None
    for line in text.splitlines():
        header = re.match(r'^([0-9a-fA-F:.]+)\s+(.+)$', line)
        if header and not line.startswith((' ', '\t')):
            if current:
                records.append(current)
            current = {'address': header.group(1), 'description': header.group(2).strip()}
            continue
        if current is None:
            continue
        match = re.search(r'^(?:\s*)Lnk(Cap|Sta):.*?Speed\s+([\d.]+)GT/s(?:\s*\([^)]*\))?,\s*Width\s+x(\d+)', line)
        if not match:
            continue
        kind, speed, width = match.group(1), float(match.group(2)), int(match.group(3))
        current[f'{kind.lower()}_speed_gtps'] = speed
        current[f'{kind.lower()}_width'] = width
        current[f'{kind.lower()}_generation'] = speed_to_gen.get(speed)
    if current:
        records.append(current)
    return records


def parse_nvme_list(text: str) -> list[dict]:
    """Parse nvme-cli table rows into device and raw capacity fields."""
    rows = []
    for line in text.splitlines():
        match = re.search(r'/dev/nvme\d+n\d+', line)
        if match:
            rows.append({'device': match[0], 'raw': line.strip()})
    return rows


def parse_lsblk_nvme(text: str) -> list[dict]:
    """Parse ``lsblk -d -o NAME,MODEL,SIZE,ROTA,TYPE`` NVMe rows."""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or not re.match(r'nvme\d+n\d+', parts[0]):
            continue
        rows.append({
            'device': '/dev/' + parts[0],
            'model': ' '.join(parts[1:-3]) if len(parts) >= 5 else '',
            'size': parts[-3] if len(parts) >= 3 else '',
            'rota': parts[-2] if len(parts) >= 2 else '',
            'type': parts[-1] if parts else '',
        })
    return rows


def parse_lsblk_disks(text: str) -> list[dict]:
    """Parse all physical disks from ``lsblk -d -o NAME,MODEL,SIZE,ROTA,TYPE``."""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0] in {'NAME', 'NAME,MODEL,SIZE,ROTA,TYPE'}:
            continue
        if len(parts) < 5 or parts[-1].lower() != 'disk':
            continue
        name = parts[0]
        if name.startswith(('loop', 'ram', 'sr')):
            continue
        rows.append({'device': '/dev/' + name, 'model': ' '.join(parts[1:-3]),
                     'size': parts[-3], 'rota': parts[-2], 'type': parts[-1]})
    return rows


def parse_nvme_smart_log(text: str) -> dict:
    """Parse NVMe SMART counters relevant to media/controller health."""
    result = {}
    aliases = {
        'critical_warning': 'critical_warning',
        'media_errors': 'media_errors',
        'num_err_log_entries': 'num_err_log_entries',
        'num_err_log_entries': 'num_err_log_entries',
    }
    for line in text.splitlines():
        if ':' not in line:
            continue
        key, value = (part.strip() for part in line.split(':', 1))
        normalized = re.sub(r'[^a-z0-9]+', '_', key.lower()).strip('_')
        normalized = aliases.get(normalized, normalized)
        match = re.search(r'-?\d+', value)
        if normalized in ('critical_warning', 'media_errors', 'num_err_log_entries') and match:
            result[normalized] = int(match[0])
    return result


def parse_nvbandwidth(text: str, test_name: str) -> dict:
    """Read SUM output and waived tests from nvbandwidth."""
    rows, total, aggregate_total, waived_reason = [], None, None, None
    active = False
    table_headers = []
    for line in text.splitlines():
        waived = re.match(rf'^Waived\s+{re.escape(test_name)}:\s*(.+)$', line)
        if waived:
            waived_reason = waived[1].strip() or 'nvbandwidth waived the test'
        if line.startswith('Running '):
            # Older captured output ends in " benchmark"; v0.11 uses a
            # trailing period and prints a compact matrix below the header.
            active = line in (f'Running {test_name}.', f'Running {test_name} benchmark')
            table_headers = []
        header_line = False
        if active:
            header = re.match(r'^\s+(\d+(?:\s+\d+)*)\s*$', line)
            if header:
                table_headers = header[1].split()
                header_line = True
        match = re.match(r'SUM\s+(?:(\S+)\s+)?([\d.eE+-]+)(?:\s+GB/s)?\s*$', line)
        if match and (match[1] == test_name or (match[1] is None and active)):
            total = float(match[2])
        # nvbandwidth v1.0 emits two component SUMs and a final aggregate
        # for bidirectional GPU-to-GPU tests, e.g. ``<name>_total``.  The
        # aggregate is the value that represents the requested test.
        if match and match[1] == f'{test_name}_total':
            aggregate_total = float(match[2])
        if active and not header_line:
            row = re.match(r'(.+):\s+([\d.]+)\s+GB/s', line)
            if row:
                rows.append({'label': row[1], 'gbs': float(row[2])})
            elif table_headers:
                matrix = re.match(r'^\s*(\d+)\s+((?:[\d.]+\s*)+)$', line)
                if matrix:
                    values = matrix[2].split()
                    rows.extend({'label': f'GPU {gpu}', 'gbs': float(value)}
                                 for gpu, value in zip(table_headers, values))
    return {'sum_gbs': total if total is not None else aggregate_total,
            'rows': rows, 'waived': waived_reason is not None,
            'waived_reason': waived_reason}


def parse_gpu_burn(text: str) -> dict:
    """Parse wilicc progress vectors and gpu-fryer summary lines.

    Sources: wilicc/gpu-burn gpu_burn-drv.cpp; huggingface/gpu-fryer README.
    Error counters are cumulative; preserve the maximum, not their sum over time.
    """
    gpus, faulty = {}, False

    def record(gid, rate, errors=0, temp=None):
        gpu = gpus.setdefault(gid, {'gpu_id': gid, 'gflops': rate, 'errors': 0})
        gpu['gflops'] = rate
        gpu['errors'] = max(gpu['errors'], errors)
        if temp is not None:
            gpu['temp_c'] = max(gpu.get('temp_c', temp), temp)

    current = None
    for line in text.replace('\r', '\n').splitlines():
        if 'FAULTY' in line or 'DIED!' in line:
            faulty = True
        if "proc'd:" in line and 'errors:' in line:
            rates = re.findall(r'\(([\d.]+) Gflop/s\)', line, re.IGNORECASE)
            errors = re.findall(r'\d+', line.split('errors:', 1)[1].split('temps:')[0])
            temps = re.findall(r'(\d+) C|(--)', line.split('temps:')[-1])
            for i, rate in enumerate(rates):
                temp = float(temps[i][0]) if i < len(temps) and temps[i][0] else None
                record(i, float(rate), int(errors[i]) if i < len(errors) else 0, temp)
        m = re.search(r'GPU\s*#?(\d+):\s*([\d.]+)\s+Gflops?/s', line, re.IGNORECASE)
        if m:
            current = int(m[1])
            err = re.search(r'(\d+) errors', line)
            temp = re.search(r'temp\s+([\d.]+)', line)
            record(current, float(m[2]), int(err[1]) if err else 0,
                   float(temp[1]) if temp else None)
        if current is not None and 'Temperature:' in line:
            m = re.search(r'max:\s*([\d.]+)', line)
            if m:
                record(current, gpus[current]['gflops'], temp=float(m[1]))
    count = sum(g['errors'] for g in gpus.values())
    return {'per_gpu': sorted(gpus.values(), key=lambda g: g['gpu_id']),
            'errors': bool(count or faulty), 'error_count': count}


def parse_gpu_samples(text: str) -> dict:
    """nvidia-smi index,temperature.gpu,power.draw[,throttle] CSV."""
    peaks = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(',')]
        if len(parts) not in (3, 4) or not parts[0].isdigit():
            continue
        gpu = peaks.setdefault(parts[0], {})
        for key, value in zip(('temp_c', 'power_w'), parts[1:]):
            if key == 'power_w' and value.lower().startswith(('no throttle', 'none')):
                continue
            try:
                number = float(value)
            except ValueError:
                continue
            if math.isfinite(number):
                gpu[key] = max(gpu.get(key, number), number)
        if len(parts) == 4 and parts[3] and parts[3].lower() not in ('none', 'no throttle'):
            gpu.setdefault('throttle_reasons', set()).add(parts[3])
    for gpu in peaks.values():
        if isinstance(gpu.get('throttle_reasons'), set):
            gpu['throttle_reasons'] = sorted(gpu['throttle_reasons'])
    return peaks


def parse_babelstream(text: str) -> dict:
    """Read native BabelStream rows; normalize default MB/s to decimal GB/s."""
    benchmarks, scale = {}, 1.0
    for line in text.splitlines():
        if 'MB/s' in line:
            scale = 0.001
        elif 'GB/s' in line:
            scale = 1.0
        m = re.match(r'\s*(Copy|Mul|Add|Triad|Dot):?\s+([\d.eE+-]+)', line)
        if m:
            benchmarks.setdefault(m[1].lower(), []).append(float(m[2]) * scale)
    return {'benchmarks': benchmarks}


def parse_dcgmi_json(text: str) -> dict:
    """Read NVIDIA's test_categories/tests/results JSON and legacy GPU captures.

    Schema: https://github.com/NVIDIA/DCGM/blob/master/testing/python3/dcgm_diag_schema.json
    """
    tests = []
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise TypeError('expected a JSON object')
        diag = data.get('DCGM Diagnostic', data.get('DCGM GPU Diagnostic', {}))
        runtime_error = diag.get('runtime_error')
        for category in diag.get('test_categories', []):
            for test in category.get('tests', []):
                results = list(test.get('results', []))
                statuses = [str(r.get('status', 'UNKNOWN')).upper() for r in results]
                if test.get('test_summary'):
                    statuses.append(str(test['test_summary'].get('status', 'UNKNOWN')).upper())
                normalized = [{'WARNING': 'WARN', 'SKIPPED': 'SKIP'}.get(s, s)
                              for s in statuses]
                if 'FAIL' in normalized or not normalized:
                    outcome = 'FAIL'
                elif any(s not in ('PASS', 'SKIP') for s in normalized):
                    outcome = 'WARN'
                elif all(s == 'SKIP' for s in normalized):
                    outcome = 'SKIP'
                else:
                    outcome = 'PASS'
                tests.append({'name': test['name'], 'result': outcome, 'results': results})
        for gpu in data.get('gpus', []):
            for test in gpu.get('tests', []):
                tests.append({'name': test['name'], 'gpu_id': gpu.get('gpu_id'),
                              'result': str(test.get('result', 'UNKNOWN')).upper()})
        for test in tests:
            test['result'] = {'WARNING': 'WARN', 'SKIPPED': 'SKIP'}.get(
                test['result'], test['result'])
        if runtime_error or not tests or any(t['result'] == 'FAIL' for t in tests):
            status = 'FAIL'
        elif any(t['result'] not in ('PASS', 'SKIP') for t in tests):
            status = 'WARN'
        elif all(t['result'] == 'SKIP' for t in tests):
            status = 'SKIP'
        else:
            status = 'PASS'
        return {'tests': tests, 'status': status, 'runtime_error': runtime_error}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {'tests': [], 'status': 'FAIL', 'runtime_error': 'invalid diagnostic JSON'}


def parse_perftest(text: str, kind: str) -> dict:
    """perftest BW average (Gb/sec) or latency average (usec), not peak/min.

    https://github.com/linux-rdma/perftest (default report columns)
    """
    rows = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < (5 if kind == 'bw' else 9) or not fields[0].isdigit():
            continue
        try:
            value = float(fields[3 if kind == 'bw' else 5])
            if math.isfinite(value) and value > 0:
                rows.append({'size': int(fields[0]), 'value': value})
        except ValueError:
            continue
    return {'rows': rows, 'value': rows[-1]['value'] if rows else None}


def parse_nccl(text: str) -> dict:
    """nccl-tests performance.cu table: retain both placement variants.

    https://github.com/NVIDIA/nccl-tests/blob/master/src/common.cu
    """
    rows = []
    for line in text.splitlines():
        f = line.split()
        if len(f) != 13 or not f[0].isdigit():
            continue
        try:
            row = {'size': int(f[0])}
            for label, offset in (('out_of_place', 5), ('in_place', 9)):
                values = [float(v) for v in f[offset:offset + 3]]
                if not all(math.isfinite(v) and v >= 0 for v in values):
                    raise ValueError('invalid performance value')
                row[label] = dict(zip(('time_us', 'algbw', 'busbw'), values))
                row[label]['wrong'] = None if f[offset + 3] == 'N/A' else int(f[offset + 3])
            rows.append(row)
        except ValueError:
            continue
    return {'rows': rows, 'largest': max(rows, key=lambda r: r['size']) if rows else None}


def parse_ip_addresses(text: str) -> dict:
    """ip -j address output, indexed by interface; exclude tentative addresses."""
    result = {}
    for interface in json.loads(text):
        result[interface['ifname']] = [a for a in interface.get('addr_info', [])
                                       if not a.get('tentative') and not a.get('dadfailed')]
    return result


def parse_gpu_topology(text: str) -> dict:
    """Read the nvidia-smi topo -m matrix header, excluding NIC legend text."""
    for line in text.splitlines():
        line = re.sub(r'\x1b\[[0-9;]*m', '', line)
        fields = line.split()
        if fields and re.fullmatch(r'GPU\d+', fields[0]):
            gpus = [f for f in fields if re.fullmatch(r'GPU\d+', f)]
            nics = [f for f in fields if re.fullmatch(r'NIC\d+', f)]
            if len(gpus) > 1 or 'CPU' in fields:
                return {'gpus': gpus, 'nics': nics}
    return {'gpus': [], 'nics': []}


def parse_gpu_topology_affinity(text: str) -> dict:
    """Extract CPU/NUMA affinity columns from ``nvidia-smi topo -m``."""
    rows = {}
    has_affinity = any('CPU Affinity' in line and 'NUMA Affinity' in line
                       for line in text.splitlines())
    if not has_affinity:
        return {'available': False, 'rows': rows}
    for line in text.splitlines():
        fields = line.split()
        if not fields or not re.fullmatch(r'GPU\d+', fields[0]) or len(fields) < 4:
            continue
        # The final three columns are CPU affinity, NUMA affinity and GPU NUMA ID.
        cpu, numa, gpu_numa = fields[-3:]
        rows[fields[0]] = {'cpu_affinity': cpu, 'numa_affinity': numa,
                           'gpu_numa_id': gpu_numa}
    return {'available': bool(rows), 'rows': rows}


def parse_ethtool_link(text: str) -> dict:
    """Read negotiated speed and carrier from ethtool output."""
    speed = re.search(r'^\s*Speed:\s*(\d+)Mb/s\s*$', text, re.MULTILINE)
    link = re.search(r'^\s*Link detected:\s*(yes|no)\s*$', text, re.MULTILINE | re.IGNORECASE)
    return {'speed_mbps': int(speed.group(1)) if speed else None,
            'link': link.group(1).lower() if link else None}


def parse_ethtool_info(text: str) -> dict:
    """Read driver and firmware fields from ``ethtool -i`` output."""
    fields = {}
    for line in text.splitlines():
        key, separator, value = line.partition(':')
        if separator and key.strip() in {'driver', 'version', 'firmware-version', 'bus-info'}:
            fields[key.strip().replace('-', '_')] = value.strip() or None
    return fields


def parse_lldp_peer(text: str) -> dict:
    """Read lldpcli keyvalue peer fields, keeping multiple advertised peers."""
    fields = [line.split('=', 1) for line in text.splitlines() if '=' in line]
    return {name: [v for k, v in fields if k.endswith(suffix)]
            for name, suffix in [('peer_chassis', '.chassis.name'), ('peer_port', '.port.ifname')]}


def parse_ping_loss(text: str) -> dict:
    """Extract the packet-loss percentage from Linux ping summary output."""
    match = re.search(r'(\d+(?:\.\d+)?)%\s+packet loss', text)
    return {'loss_pct': float(match.group(1)) if match else None}


def parse_iperf3(text: str) -> dict:
    """Extract received TCP throughput from iperf3 JSON."""
    data = json.loads(text)
    if data.get('error'):
        raise ValueError('iperf3 reported failure')
    bits = float(data['end']['sum_received']['bits_per_second'])
    if not math.isfinite(bits) or bits < 0:
        raise ValueError('negative throughput')
    return {'gbps': bits / 1e9}


def parse_fio(text: str, writing: bool) -> dict:
    """Extract fio bandwidth and IOPS from one grouped job."""
    entries = json.loads(text)['jobs']
    if not entries or any(j.get('error', 0) for j in entries):
        raise ValueError('fio reported failure')
    values = entries[0]['write' if writing else 'read']
    mib = float(values['bw_bytes']) / (1024 * 1024)
    iops = float(values['iops'])
    if not all(math.isfinite(v) and v >= 0 for v in (mib, iops)):
        raise ValueError('invalid fio metrics')
    return {'mib_s': mib, 'iops': iops}


def parse_os_release(text: str) -> dict:
    """Extract OS identifiers from os-release without evaluating shell content."""
    import shlex

    result = {}
    for line in text.splitlines():
        if '=' not in line or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        if key not in ('ID', 'ID_LIKE', 'PRETTY_NAME'):
            continue
        try:
            parts = shlex.split(value, comments=True)
        except ValueError:
            continue
        if len(parts) == 1:
            result[key.lower()] = parts[0]
    return result


def parse_oca_package(text: str, manager: str) -> dict:
    """Extract the installed OCA package version from a package query."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if manager == 'rpm':
        version = lines[0] if len(lines) == 1 else ''
    elif manager == 'dpkg':
        fields = lines[0].split() if len(lines) == 1 else []
        version = fields[1] if len(fields) == 2 and fields[0] == 'ii' else ''
    elif manager == 'snap':
        rows = [line.split() for line in lines if line.split()[0] == 'oracle-cloud-agent']
        enabled = [row for row in rows if len(row) >= 6 and 'disabled' not in row[5].split(',')]
        version = enabled[0][1] if len(enabled) == 1 else ''
    else:
        raise ValueError('unknown package manager')
    if not re.fullmatch(r'[0-9][A-Za-z0-9.+:~_-]*', version):
        return {'version': None}
    return {'version': version}


def parse_oca_version_core(version: str) -> dict:
    """Read a numeric core only when the suffix cannot denote a prerelease."""
    match = re.fullmatch(r'(\d+(?:\.\d+)*)(?:-\d+(?:\.\d+)*)?', version)
    return {'components': tuple(map(int, match.group(1).split('.'))) if match else None}
