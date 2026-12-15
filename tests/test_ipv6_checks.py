"""Address-family selection for shared network checks."""
from pathlib import Path

import pytest

import gputest.checks  # noqa: F401
from gputest.cli import _resolve_checks
from gputest.core import RunContext, load_config, run_checks

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('family,flag,address', [('ipv4', '-4', '10.0.0.1'), ('ipv6', '-6', '2001:db8::1')])
def test_network_checks_select_family(tmp_path, monkeypatch, family, flag, address):
    cfg = load_config(ROOT / 'config', sku='gb300')
    cfg['_ip_family'] = family
    cfg[family]['dns_names'] = ['gpu.example']
    cfg[family]['oci_endpoints'] = ['https://gpu.example']
    cfg['network_ping'].update(enabled=True, paths=[{'family': family, 'source': address, 'target': address}])
    cfg['tcp_bandwidth'].update(enabled=True, paths=[{'family': family, 'source': address, 'target': address,
                                                     'port': 5201, 'min_gbps': 1}])
    ctx = RunContext(cfg, 'gb300', [], mock=True, results_dir=tmp_path)
    original = ctx.run
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        return original(cmd, **kwargs)

    monkeypatch.setattr(ctx, 'run', run)
    names = ['network_config', 'network_dns', 'network_oci', 'network_ping', 'tcp_bandwidth']
    assert [r.status for r in run_checks(names, ctx)] == ['PASS'] * len(names)
    for tool in ('ip', 'curl', 'ping', 'iperf3'):
        assert all(flag in command for command in commands if command[0] == cfg['tools'][tool])
    assert any(('ahostsv6' if family == 'ipv6' else 'ahostsv4') in command for command in commands)


def test_profiles_share_levels_and_paths_are_family_specific(tmp_path):
    cfg = load_config(ROOT / 'config', sku='gb300')
    assert _resolve_checks('extended', None, cfg, 'ipv4') == _resolve_checks('extended', None, cfg, 'ipv6')
    assert not any(name.startswith('ipv6_') for name in _resolve_checks('extended', None, cfg))
    cfg['_ip_family'] = 'ipv6'
    cfg['network_ping'].update(enabled=True, paths=[{'family': 'ipv4', 'source': '10.0.0.1', 'target': '10.0.0.2'}])
    ctx = RunContext(cfg, 'gb300', [], results_dir=tmp_path)
    assert run_checks(['network_ping'], ctx)[0].status == 'SKIP'


def test_selected_ipv6_applies_to_nccl(tmp_path, monkeypatch):
    import gputest.multihost_checks as checks
    cfg = load_config(ROOT / 'config', sku='gb300')
    cfg['_ip_family'] = 'ipv6'
    ctx = RunContext(cfg, 'gb300', ['node1', 'node2'], results_dir=tmp_path)
    # Capture the shared NCCL command through its dry-run path.
    ctx.mock = True
    ctx.dry_run = True
    commands = []
    original = ctx.run
    def run(cmd, **kwargs):
        commands.append((cmd, kwargs))
        return original(cmd, **kwargs)
    monkeypatch.setattr(ctx, 'run', run)
    assert checks.nccl_multi_allreduce(ctx).name == 'nccl_multi_allreduce'
    assert any('NCCL_SOCKET_FAMILY=AF_INET6' in cmd for cmd, _ in commands)


@pytest.mark.parametrize('family,has_ipv6', [('ipv4', False), ('ipv6', True)])
def test_rdma_uses_selected_family(tmp_path, capsys, family, has_ipv6):
    cfg = load_config(ROOT / 'config', sku='gb300')
    cfg['_ip_family'] = family
    ctx = RunContext(cfg, 'gb300', ['n1', 'n2'], mock=True, dry_run=True,
                     network_mode='multiplanar', results_dir=tmp_path)
    result = run_checks(['rdma_perf'], ctx)[0]
    assert result.status == 'SKIP'
    commands = [line for line in capsys.readouterr().out.splitlines() if 'ib_write_' in line]
    assert commands
    assert all(('--ipv6' in command) == has_ipv6 for command in commands)
