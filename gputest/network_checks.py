"""IP address and OCI endpoint checks for the selected address family."""

import ipaddress
import json

from gputest.core import Result, check


def _family(ctx):
    return ctx.config.get('_ip_family', 'ipv4')


@check('network_config', category='diagnostics')
def network_config(ctx):
    """Check for a usable address and default route on the target host."""
    family = _family(ctx)
    version = '6' if family == 'ipv6' else '4'
    cfg = ctx.config.get(family, {})
    results = [ctx.run([ctx.config['tools']['ip'], '-j', '-' + version, *args],
                       timeout=cfg.get('timeout_s', 15), mock_fixture=f'{family}_{fixture}.json')
               for args, fixture in [(['address', 'show'], 'address'),
                                     (['route', 'show', 'default'], 'default_route')]]
    raw = '\n'.join(r.stdout + r.stderr for r in results)
    if ctx.dry_run:
        return Result('network_config', 'SKIP', 'dry-run', _raw=raw)
    if any(r.returncode for r in results):
        return Result('network_config', 'FAIL', f'{family} address or route query failed', _raw=raw)
    try:
        links, routes = (json.loads(r.stdout or '[]') for r in results)
        addresses = []
        for link in links:
            for info in link.get('addr_info', []):
                if info.get('family') != ('inet6' if version == '6' else 'inet'):
                    continue
                try:
                    address = ipaddress.ip_address(info['local'])
                except (KeyError, ValueError):
                    continue
                if not (address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast):
                    addresses.append({'interface': link.get('ifname'), 'address': str(address),
                                      'prefixlen': info.get('prefixlen')})
    except (ValueError, TypeError, AttributeError):
        return Result('network_config', 'FAIL', 'invalid ip JSON output', _raw=raw)
    issues = []
    minimum = int(cfg.get('min_global_addresses', 1))
    if len(addresses) < minimum:
        issues.append(f'found {len(addresses)} usable {family} addresses, expected at least {minimum}')
    if not routes:
        issues.append(f'{family} default route missing')
    return Result('network_config', 'FAIL' if issues else 'PASS',
                  '; '.join(issues) or f'{family} addresses and default route configured',
                  {'addresses': addresses, 'default_routes': len(routes)}, _raw=raw)


@check('network_oci', category='diagnostics')
def network_oci(ctx):
    """Check configured OCI HTTPS endpoints using the selected family."""
    family = _family(ctx)
    cfg = ctx.config.get(family, {})
    endpoints = cfg.get('oci_endpoints', [])
    if not endpoints:
        return Result('network_oci', 'SKIP', f'configure {family}.oci_endpoints')
    raw, records, issues = [], [], []
    for endpoint in endpoints:
        url = endpoint if isinstance(endpoint, str) else endpoint['url']
        timeout = cfg.get('timeout_s', 15)
        rr = ctx.run([ctx.config['tools']['curl'], '-6' if family == 'ipv6' else '-4',
                      '-fsS', '--max-time', str(timeout), url], timeout=timeout + 5,
                     mock_fixture='empty.txt')
        raw.append(rr.stdout + rr.stderr)
        records.append({'url': url, 'returncode': rr.returncode})
        if not ctx.dry_run and rr.returncode:
            issues.append(f'{url}: {family} HTTPS request failed')
    return Result('network_oci', 'SKIP' if ctx.dry_run else ('FAIL' if issues else 'PASS'),
                  'dry-run' if ctx.dry_run else ('; '.join(issues) or f'{family} endpoints reachable'),
                  {'tests': records}, _raw='\n'.join(raw))
