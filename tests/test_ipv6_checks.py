"""IPv6-only profile checks."""

import json
from pathlib import Path

import gputest.checks  # noqa: F401
from gputest.cli import _resolve_checks, build_parser
from gputest.core import RunContext, RunResult, load_config, run_checks

ROOT = Path(__file__).resolve().parents[1]


def context(tmp_path):
    return RunContext(load_config(ROOT / 'config', sku='gb300'), 'gb300', [], mock=False,
                      results_dir=tmp_path)


def test_ipv6_profile_is_selected_only_when_requested():
    cfg = load_config(ROOT / 'config', sku='gb300')
    assert 'ipv6_config' not in _resolve_checks('basic', None, cfg)
    assert _resolve_checks('basic', None, cfg, 'ipv6')[0] == 'ipv6_config'
    args = build_parser().parse_args(['run', '--sku', 'gb300', '--ip-family', 'ipv6'])
    assert args.ip_family == 'ipv6'


def test_ipv6_config_accepts_global_address_and_default_route(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    addr = json.dumps([{'ifname': 'eth0', 'addr_info': [
        {'family': 'inet6', 'local': '2001:db8::10', 'prefixlen': 64},
        {'family': 'inet6', 'local': 'fe80::10', 'prefixlen': 64}]}])
    route = json.dumps([{'dst': '::/0', 'gateway': '2001:db8::1', 'dev': 'eth0'}])

    def fake_run(cmd, **kwargs):
        return RunResult(route if 'route' in cmd else addr, '', 0, 0.01)

    monkeypatch.setattr(ctx, 'run', fake_run)
    result = run_checks(['ipv6_config'], ctx)[0]
    assert result.status == 'PASS'
    assert result.metrics['nodes'][0]['addresses'][0]['address'] == '2001:db8::10'


def test_ipv6_connectivity_and_dns(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    ctx.config['ipv6']['connectivity_paths'] = [{'source': '2001:db8::10', 'target': '2001:db8::11'}]
    ctx.config['ipv6']['dns_names'] = ['gpu.example']

    def fake_run(cmd, **kwargs):
        if cmd[0] == 'getent':
            return RunResult('2001:db8::11 STREAM gpu.example\n', '', 0, 0.01)
        return RunResult('3 packets transmitted, 3 received, 0% packet loss\n', '', 0, 0.01)

    monkeypatch.setattr(ctx, 'run', fake_run)
    results = run_checks(['ipv6_connectivity', 'ipv6_dns'], ctx)
    assert [r.status for r in results] == ['PASS', 'PASS']
