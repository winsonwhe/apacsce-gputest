"""End-to-end level, report, baseline and preflight failure behavior without GPUs."""
import json
import subprocess
from pathlib import Path

import pytest

from gputest import multihost_checks
from gputest.cli import _format_progress_result, build_parser, cmd_report, cmd_run
from gputest.core import (
    Result,
    RunContext,
    RunResult,
    load_config,
    run_checks,
    write_json,
    write_markdown,
)

ROOT = Path(__file__).resolve().parents[1]


def context(tmp_path, **kwargs):
    config = load_config(ROOT / 'config')
    config['network']['mode'] = 'multiplanar'
    return RunContext(config, 'gb300', [], mock=True, network_mode='multiplanar',
                      results_dir=tmp_path, **kwargs)


def test_all_levels_have_registered_checks(tmp_path):
    from gputest.core import get_registry
    ctx = context(tmp_path)
    registered = {entry['name'] for entry in get_registry()}
    assert all(set(names) <= registered for names in ctx.config['levels'].values())


def test_a10_profiles_omit_unavailable_fabric_checks(tmp_path):
    cfg = load_config(ROOT / 'config')
    for level in ('a10_basic', 'a10_extended'):
        checks = set(cfg['levels'][level])
        assert not checks & {
            'rdma_iface', 'gpudirect_rdma', 'rdma_perf', 'rdma_read',
            'rdma_send', 'gdr_perf', 'nccl_multi_allreduce', 'nccl_multi_alltoall',
        }
    assert {'nccl_single_allreduce', 'nccl_single_alltoall'} <= set(cfg['levels']['a10_extended'])


def test_report_sources_hints_escape_and_raw_lines(tmp_path):
    ctx = context(tmp_path)
    results = run_checks(['rdma_perf'], RunContext(ctx.config, 'gb300', ['n1', 'n2'], mock=True,
                                                 network_mode='multiplanar', results_dir=tmp_path))
    assert {t['source'] for t in results[0].thresholds} == {'PDF example'}
    failure = Result('gpu_topology', 'FAIL', 'missing GPU | NIC\nnext', _raw='line one\nline two')
    from gputest.reporting import annotate
    annotate(failure, ctx)
    raw = tmp_path / 'raw.txt'
    raw.write_text(failure._raw)
    failure.raw_output_file = str(raw)
    results.append(failure)
    jpath = write_json(results, {'sku': 'gb300'}, tmp_path)
    mpath = write_markdown(results, {'sku': 'gb300'}, tmp_path)
    assert jpath.name == f'results-{tmp_path.name}.json'
    assert mpath.name == f'results-{tmp_path.name}.md'
    assert not (tmp_path / 'results.json').exists()
    assert not (tmp_path / 'results.md').exists()
    data = json.loads(jpath.read_text())
    assert data['checks'][1]['hints'] and data['checks'][1]['thresholds']
    text = mpath.read_text()
    assert 'PDF example' in text and 'config default' in text
    assert 'missing GPU &#124; NIC<br>next' in text
    assert 'line one\nline two' in text  # do not collapse diagnostic lines
    assert 'Troubleshooting:' in text
    assert '[raw.txt](raw.txt)' in text


def test_environment_report_preserves_host_values_and_selection(tmp_path):
    from gputest.reporting import collect_environment

    ctx = context(tmp_path)
    ctx.nodes = ['host-a', 'host-b']
    ctx.config['_level'] = 'basic'
    results = [Result('nvidia_smi', 'PASS', 'GPU collected',
                      {'hosts': {'host-a': {'gpu_count': 1}, 'host-b': {'gpu_count': 2}}})]
    environment = collect_environment(ctx, results)
    assert environment['level'] == 'basic'
    assert 'cpu_inventory' in environment['not_reported']
    assert environment['nodes']['host-a']['checks']['nvidia_smi']['metrics']['gpu_count'] == 1
    assert environment['nodes']['host-b']['checks']['nvidia_smi']['metrics']['gpu_count'] == 2
    assert environment['nodes']['host-a']['system']['cpu']['value']['logical_cpus'] == 144
    meta = {'run_id': 'env-test', 'environment': environment}
    data = json.loads(write_json(results, meta, tmp_path).read_text())
    markdown = write_markdown(results, meta, tmp_path).read_text()
    payload = json.loads(markdown.split('## Machine-readable report\n\n```json\n')[1].split('\n```')[0])
    assert data['environment'] == payload['meta']['environment'] == environment
    assert '## Test environment' in markdown and 'host-b' in markdown


def test_environment_marks_unavailable_and_dry_run(tmp_path, monkeypatch):
    from gputest.core import RunResult
    from gputest.reporting import collect_environment

    ctx = context(tmp_path)
    monkeypatch.setattr(ctx, 'run', lambda *args, **kwargs: RunResult('', 'missing', 127, 0))
    environment = collect_environment(ctx, [])
    assert environment['nodes']['localhost']['system']['os'] == {'status': 'unavailable', 'reason': 'missing'}
    monkeypatch.setattr(ctx, 'run', lambda *args, **kwargs: RunResult('', '', 0, 0, skipped=True))
    assert collect_environment(ctx, [])['nodes']['localhost']['system']['cpu']['status'] == 'not collected'


@pytest.mark.parametrize('name', ['gpu_fryer'])
def test_baseline_gpu_fryer_tracks_throughput(tmp_path):
    ctx = context(tmp_path, baseline='save', baseline_file=tmp_path / 'healthy.json')
    results = run_checks([name], ctx)
    assert results[0].status == 'PASS', results[0].message
    saved = json.loads((tmp_path / 'healthy.json').read_text())
    assert saved['records']
    assert any('/gpu_fryer/' in key for key in saved['records'])
    ctx.baseline = 'compare'
    result = run_checks([name], ctx)[0]
    assert result.status == 'PASS', result.message


@pytest.mark.parametrize('name', ['nvbandwidth', 'babelstream'])
def test_baseline_local_performance_regression(tmp_path, monkeypatch, name):
    ctx = context(tmp_path, baseline='save', baseline_file=tmp_path / 'healthy.json')
    results = run_checks([name], ctx)
    assert results[-1].status == 'PASS', results[-1].message
    original = ctx.run
    ctx.baseline = 'compare'
    assert all(r.status == 'PASS' for r in run_checks([name], ctx))

    def degraded(cmd, **kwargs):
        rr = original(cmd, **kwargs)
        if name == 'nvbandwidth' and 'nvbandwidth' in cmd[0]:
            rr.stdout = rr.stdout.replace('9500.00', '9100.00')
        elif name == 'babelstream' and 'cuda-stream' in cmd[0]:
            rr.stdout = rr.stdout.replace('950', '901')
        return rr

    monkeypatch.setattr(ctx, 'run', degraded)
    # Tighten only comparison tolerance, not the fingerprinted workload.
    ctx.config['baseline']['tolerance_pct_by_check'][name] = 1
    result = run_checks([name], ctx)[0]
    assert result.status == 'FAIL', result.message
    assert any(t['source'] == 'baseline' for t in result.thresholds)
    assert result.hints


@pytest.mark.parametrize('problem', ['missing_vrf', 'unbound_vf'])
def test_vrf_failure_produces_targeted_hint(tmp_path, monkeypatch, problem):
    ctx = context(tmp_path)
    original = ctx.run

    def execute(cmd, **kwargs):
        rr = original(cmd, **kwargs)
        if cmd[:4] == ['ip', '-j', '-d', 'link']:
            links = json.loads(rr.stdout)
            if problem == 'missing_vrf':
                links = [link for link in links if link['ifname'] != 'vrf_r0']
            else:
                links[1]['master'] = 'wrong'
            rr.stdout = json.dumps(links)
        return rr

    monkeypatch.setattr(ctx, 'run', execute)
    result = run_checks(['rdma_iface'], ctx)[0]
    assert result.status == 'FAIL'
    assert 'VRF' in result.message or 'unbound VF' in result.message
    assert any('enslaved' in hint for hint in result.hints)


@pytest.mark.parametrize(('selection', 'level_args', 'expected'), [
    ('gpu_fryer', [], 'basic'),
    ('gpu_fryer', ['--level', 'extended'], 'extended'),
    ('gpu_topology', [], 'extended'),
])
def test_cli_default_level_for_burn_selection(tmp_path, capsys, selection, level_args, expected):
    ctx = context(tmp_path)
    args = build_parser().parse_args(['run', '--sku', 'gb300', '--mock', '--tests', selection,
                                     '--output-dir', str(tmp_path), *level_args])
    cmd_run(args, ctx.config)
    assert f'level={expected}' in capsys.readouterr().out
    assert ctx.config['_level'] == expected


def test_run_checks_emits_progress_events(tmp_path):
    config = load_config(ROOT / 'config')
    events = []
    ctx = RunContext(config, 'a10', [], mock=True, network_mode='single_plane',
                     results_dir=tmp_path, progress_file=tmp_path / 'progress.json',
                     progress_callback=events.append)
    run_checks(['nvidia_smi'], ctx)
    assert [event['completed'] for event in events] == [0, 0, 1]
    assert events[1]['current'] == 'nvidia_smi'
    assert events[-1]['checks'][0]['name'] == 'nvidia_smi'


def test_progress_status_colors_only_interactive(monkeypatch):
    monkeypatch.setattr('sys.stdout.isatty', lambda: True)
    assert '\033[32mline\033[0m' == _format_progress_result('PASS', 'line')
    assert '\033[31mline\033[0m' == _format_progress_result('FAIL', 'line')
    assert '\033[33mline\033[0m' == _format_progress_result('WARN', 'line')
    assert '\033[90mline\033[0m' == _format_progress_result('SKIP', 'line')
    monkeypatch.setattr('sys.stdout.isatty', lambda: False)
    assert _format_progress_result('PASS', 'line') == 'line'


def test_cli_displays_relative_report_paths(tmp_path, monkeypatch, capsys):
    ctx = context(tmp_path)
    output = tmp_path / 'run-example'
    args = build_parser().parse_args(['run', '--sku', 'gb300', '--mock', '--tests', 'gpu_topology',
                                     '--output-dir', str(output)])
    monkeypatch.chdir(tmp_path)
    cmd_run(args, ctx.config)
    text = capsys.readouterr().out
    for extension in ('json', 'md', 'pdf'):
        assert f'run-example/results-run-example.{extension}' in text
    assert 'Raw results: run-example' in text
    assert str(tmp_path) not in text


def test_cli_reports_failure_with_nonzero_status_and_rerenders(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    args = build_parser().parse_args(['run', '--sku', 'gb300', '--mock', '--tests', 'gpu_topology',
                                     '--output-dir', str(tmp_path)])
    monkeypatch.setattr('gputest.parsers.parse_gpu_topology', lambda text: {'gpus': [], 'nics': []})
    assert cmd_run(args, ctx.config) == 1
    data = json.loads((tmp_path / f'results-{tmp_path.name}.json').read_text())
    assert data['checks'][0]['hints']
    report = tmp_path / f'results-{tmp_path.name}.md'
    report.unlink()
    cmd_report(type('Args', (), {'result_dir': str(tmp_path)})(), ctx.config)
    assert 'Troubleshooting:' in report.read_text()


def test_report_rerenders_legacy_json(tmp_path):
    (tmp_path / 'results.json').write_text(json.dumps({'run_id': 'old', 'checks': []}))
    cmd_report(type('Args', (), {'result_dir': str(tmp_path)})(), {})
    assert (tmp_path / f'results-{tmp_path.name}.md').exists()
    assert not (tmp_path / 'results.md').exists()


def test_extended_dry_run_cannot_execute_or_write_baseline(tmp_path, monkeypatch):
    ctx = context(tmp_path, baseline='save', baseline_file=tmp_path / 'baseline.json', dry_run=True)
    ctx.nodes = ['n1', 'n2']
    ctx.config['_level'] = 'extended'

    def forbidden(*args, **kwargs):
        pytest.fail('dry-run executed a subprocess')

    monkeypatch.setattr(subprocess, 'run', forbidden)
    assert all(r.status == 'SKIP' for r in run_checks(ctx.config['levels']['extended'], ctx))
    assert not ctx.baseline_file.exists()
    assert not list(tmp_path.iterdir())


def test_calibration_baseline_does_not_hide_later_operational_warning(tmp_path, monkeypatch):
    ctx = context(tmp_path, baseline='save', baseline_file=tmp_path / 'healthy.json')
    ctx.nodes = ['n1', 'n2']
    run_checks(['nccl_multi_allreduce'], ctx)  # unconfigured threshold is the sole initial warning
    ctx.baseline = 'compare'
    result = run_checks(['nccl_multi_allreduce'], ctx)[0]
    assert result.status == 'PASS' and not result.hints
    assert 'using saved baseline' in result.message
    original = multihost_checks._nccl
    from gputest.core import get_registry
    entry = next(e for e in get_registry() if e['name'] == 'nccl_multi_allreduce')

    def warning(context):
        result = original(context, 'allreduce')
        result.status = 'WARN'
        result.metrics['uncalibrated'] = False
        result.message = 'operational placement warning'
        return result

    monkeypatch.setitem(entry, 'fn', warning)
    result = run_checks(['nccl_multi_allreduce'], ctx)[0]
    assert result.status == 'FAIL' and 'status regressed' in result.message


def test_unknown_check_fails_and_missing_tool_cannot_be_saved(tmp_path, monkeypatch):
    ctx = context(tmp_path, baseline='save', baseline_file=tmp_path / 'healthy.json')
    assert run_checks(['typo'], ctx)[0].status == 'FAIL'
    monkeypatch.setattr(ctx, 'run', lambda *a, **k: RunResult('', 'missing', 127, 0))
    result = run_checks(['nvbandwidth'], ctx)[-1]
    assert result.status == 'FAIL' and not ctx.baseline_file.exists()


def test_markdown_groups_identical_per_node_outcomes(tmp_path):
    from gputest.reporting import write_markdown
    hosts = {f'gpu-{i}': {'status': 'PASS', 'message': 'GPU collected',
                          'metrics': {'gpu_count': 4}, 'thresholds': [], 'hints': []}
             for i in range(12)}
    hosts['gpu-11'] = {'status': 'WARN', 'message': 'driver mismatch',
                       'metrics': {'gpu_count': 3}, 'thresholds': [], 'hints': ['check driver']}
    result = Result('nvidia_smi', 'WARN', '12 nodes checked',
                    {'nodes': list(hosts), 'hosts': {n: p['metrics'] for n, p in hosts.items()},
                     'host_results': hosts})
    text = write_markdown([result], {'run_id': 'group-test'}, tmp_path).read_text()
    assert '2 unique outcome groups across 12 nodes' in text
    assert text.split('## Machine-readable report')[0].count('GPU collected') == 2
    assert 'gpu-0, gpu-1' in text
    assert 'driver mismatch' in text

@pytest.mark.parametrize('name', ['gpu_fryer', 'gpu_burn'])
def test_stress_reports_keep_commands_without_command_output(tmp_path, name):
    from gputest.core import Result, write_pdf

    result = Result(name, 'PASS', _raw='check output', command_outputs=[
        '# cmd: stress --duration 60\nlarge command output\n',
        '# cmd: nvidia-smi\nsample output\n',
    ])
    expected = ['# cmd: stress --duration 60', '# cmd: nvidia-smi']
    data = json.loads(write_json([result], {}, tmp_path).read_text())
    assert data['checks'][0]['command_outputs'] == expected
    markdown = write_markdown([result], {}, tmp_path).read_text()
    payload = json.loads(markdown.split('## Machine-readable report\n\n```json\n')[1].split('\n```')[0])
    assert payload['checks'][0]['command_outputs'] == expected
    assert payload['checks'][0]['raw_output'] == 'check output'
    assert 'large command output' not in markdown and 'sample output' not in markdown
    assert '# cmd: stress --duration 60' in markdown
    pdf = write_pdf([result], {}, tmp_path).read_bytes()
    assert b'command: stress --duration 60' in pdf
    assert b'large command output' not in pdf and b'sample output' not in pdf
    assert result.command_outputs[0].endswith('large command output\n')


def test_stress_report_deduplicates_repeated_sampling_commands(tmp_path):
    from gputest.core import Result
    from gputest.reporting import write_markdown

    sample = '# cmd: ssh host nvidia-smi\n0, 65, 1150\n'
    result = Result('gpu_burn', 'PASS', command_outputs=[
        '# cmd: /opt/gpu_burn -m 90% 120\nworkload output\n',
        sample,
        sample,
    ])

    markdown = write_markdown([result], {}, tmp_path).read_text()
    commands = markdown.split('Commands and output:\n\n````text\n', 1)[1].split(
        '\n````', 1
    )[0]
    assert commands.count('# cmd: ssh host nvidia-smi') == 1
    assert result.command_outputs.count(sample) == 2
