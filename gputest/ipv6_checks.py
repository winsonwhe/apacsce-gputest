"""Explicit IPv6-only checks.

These checks are deliberately separate from the existing IPv4 checks.  They
are selected only by ``--ip-family ipv6`` (or an explicit ``--tests`` list).
"""

from __future__ import annotations

import ipaddress
import json

from gputest.core import Result, check


def _run(ctx, cmd, fixture, timeout=15, node=None):
    return ctx.run(cmd, node=node, timeout=timeout, mock_fixture=fixture)


def _nodes(ctx):
    return ctx.nodes or [None]


@check('ipv6_config', category='ipv6')
def ipv6_config(ctx):
    """Verify global IPv6 addresses and a default route on each target host."""
    cfg = ctx.config.get('ipv6', {})
    records, raw, issues = [], [], []
    for node in _nodes(ctx):
        addr = _run(ctx, [ctx.config['tools']['ip'], '-j', '-6', 'address', 'show'],
                    'ipv6_address.json', cfg.get('timeout_s', 15), node=node)
        route = _run(ctx, [ctx.config['tools']['ip'], '-j', '-6', 'route', 'show', 'default'],
                     'ipv6_default_route.json', cfg.get('timeout_s', 15), node=node)
        raw.extend([addr.stdout + addr.stderr, route.stdout + route.stderr])
        if ctx.dry_run:
            continue
        if addr.returncode or route.returncode:
            issues.append(f'{node or "localhost"}: IPv6 address or route query failed')
            continue
        try:
            links = json.loads(addr.stdout or '[]')
            routes = json.loads(route.stdout or '[]')
        except json.JSONDecodeError:
            issues.append(f'{node or "localhost"}: invalid ip JSON output')
            continue
        globals_found = []
        for link in links:
            for info in link.get('addr_info', []):
                if info.get('family') != 'inet6':
                    continue
                try:
                    address = ipaddress.IPv6Address(info['local'])
                except (KeyError, ipaddress.AddressValueError):
                    continue
                if address.is_global or address.is_private:
                    globals_found.append({'interface': link.get('ifname'),
                                          'address': info['local'],
                                          'prefixlen': info.get('prefixlen')})
        minimum = int(cfg.get('min_global_addresses', 1))
        if len(globals_found) < minimum:
            issues.append(f'{node or "localhost"}: found {len(globals_found)} routable IPv6 address(es), expected at least {minimum}')
        if not routes:
            issues.append(f'{node or "localhost"}: IPv6 default route missing')
        records.append({'node': node or 'localhost', 'addresses': globals_found,
                        'default_routes': len(routes)})
    status = 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS')
    return Result('ipv6_config', status,
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'IPv6 addresses and default route are configured'),
                  {'nodes': records}, _raw='\n'.join(raw))


@check('ipv6_connectivity', category='ipv6')
def ipv6_connectivity(ctx):
    """Run configured IPv6 ping paths without changing network_ping behavior."""
    cfg = ctx.config.get('ipv6', {})
    paths = cfg.get('connectivity_paths', [])
    if not paths:
        return Result('ipv6_connectivity', 'SKIP', 'configure ipv6.connectivity_paths')
    records, raw, issues = [], [], []
    for path in paths:
        cmd = [ctx.config['tools']['ping'], '-6', '-c', str(cfg.get('ping_count', 3)),
               '-W', str(cfg.get('ping_wait_s', 2))]
        if path.get('source'):
            cmd += ['-I', path['source']]
        cmd.append(path['target'])
        rr = _run(ctx, cmd, 'ipv6_ping.txt', cfg.get('timeout_s', 15), node=path.get('node'))
        raw.append(f'$ {" ".join(cmd)}\n{rr.stdout}{rr.stderr}')
        if ctx.dry_run:
            continue
        if rr.returncode:
            issues.append(f'{path.get("source", "default")} -> {path["target"]}: ping failed')
        records.append({'source': path.get('source'), 'target': path['target'],
                        'returncode': rr.returncode})
    return Result('ipv6_connectivity', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'configured IPv6 paths are reachable'),
                  {'tests': records}, _raw='\n'.join(raw))


@check('ipv6_dns', category='ipv6')
def ipv6_dns(ctx):
    """Verify configured names resolve to IPv6 addresses."""
    names = ctx.config.get('ipv6', {}).get('dns_names', [])
    if not names:
        return Result('ipv6_dns', 'SKIP', 'configure ipv6.dns_names')
    records, raw, issues = [], [], []
    for name in names:
        rr = _run(ctx, [ctx.config['tools'].get('getent', 'getent'), 'ahostsv6', name],
                  'ipv6_getent.txt', ctx.config.get('ipv6', {}).get('timeout_s', 15), node=ctx.target_node)
        raw.append(f'$ getent ahostsv6 {name}\n{rr.stdout}{rr.stderr}')
        addresses = [] if ctx.dry_run else [line.split()[0] for line in rr.stdout.splitlines()
                                             if line.split() and ':' in line.split()[0]]
        if not ctx.dry_run and (rr.returncode or not addresses):
            issues.append(f'{name}: no IPv6 DNS result')
        records.append({'name': name, 'addresses': addresses})
    return Result('ipv6_dns', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'configured names have AAAA results'),
                  {'tests': records}, _raw='\n'.join(raw))


@check('ipv6_tcp_bandwidth', category='ipv6')
def ipv6_tcp_bandwidth(ctx):
    """Measure configured IPv6 TCP paths with iperf3."""
    cfg = ctx.config.get('ipv6', {})
    paths = cfg.get('tcp_paths', [])
    if not paths:
        return Result('ipv6_tcp_bandwidth', 'SKIP', 'configure ipv6.tcp_paths')
    records, raw, issues = [], [], []
    for path in paths:
        cmd = [ctx.config['tools']['iperf3'], '-6', '-c', path['target'],
               '-B', path['source'], '-p', str(path['port']),
               '-t', str(path.get('duration_s', 10)), '-P', str(path.get('parallel_streams', 1)), '-J']
        if path.get('reverse'):
            cmd.append('-R')
        rr = _run(ctx, cmd, 'ipv6_iperf3.json', cfg.get('timeout_s', 120), node=path.get('node'))
        raw.append(f'$ {" ".join(cmd)}\n{rr.stdout}{rr.stderr}')
        if ctx.dry_run:
            continue
        try:
            if rr.returncode:
                raise ValueError
            intervals = json.loads(rr.stdout).get('end', {}).get('sum_received', {})
            gbps = float(intervals['bits_per_second']) / 1e9
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            issues.append(f'{path["target"]}: IPv6 iperf3 failed or output incomplete')
            continue
        records.append({'source': path['source'], 'target': path['target'], 'gbps': gbps})
        minimum = path.get('min_gbps')
        if minimum is not None and gbps < minimum:
            issues.append(f'{path["target"]}: {gbps:.2f} Gb/s below {minimum}')
    return Result('ipv6_tcp_bandwidth', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'IPv6 TCP paths meet configured thresholds'),
                  {'tests': records}, _raw='\n'.join(raw))


@check('ipv6_oci', category='ipv6')
def ipv6_oci(ctx):
    """Check configured OCI HTTPS endpoints over IPv6."""
    endpoints = ctx.config.get('ipv6', {}).get('oci_endpoints', [])
    if not endpoints:
        return Result('ipv6_oci', 'SKIP', 'configure ipv6.oci_endpoints')
    records, raw, issues = [], [], []
    for endpoint in endpoints:
        url = endpoint if isinstance(endpoint, str) else endpoint['url']
        rr = _run(ctx, [ctx.config['tools']['curl'], '-6', '-fsS', '--max-time',
                        str(ctx.config.get('ipv6', {}).get('timeout_s', 15)), url],
                  'ipv6_oci.txt', ctx.config.get('ipv6', {}).get('timeout_s', 15) + 5,
                  node=ctx.target_node)
        raw.append(f'$ curl -6 -fsS {url}\n{rr.stdout}{rr.stderr}')
        if not ctx.dry_run and rr.returncode:
            issues.append(f'{url}: IPv6 HTTPS request failed')
        records.append({'url': url, 'returncode': rr.returncode})
    return Result('ipv6_oci', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or 'OCI IPv6 endpoints reachable'),
                  {'tests': records}, _raw='\n'.join(raw))
