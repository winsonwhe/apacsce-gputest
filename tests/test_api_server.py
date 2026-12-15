"""Controller validation and CLI integration without GPU hardware."""
import time
from types import SimpleNamespace

import pytest

import gputest.api_server as api_server
from gputest.api_server import Controller


def test_nodes_reject_invalid_or_duplicate_hosts(tmp_path):
    controller = Controller(tmp_path)
    for nodes in ([{'host': '-bad'}], [{'host': 'node', 'user': '-bad'}],
                  [{'host': 'node', 'port': 0}], [{'host': 'node'}, {'host': 'node'}]):
        with pytest.raises(ValueError):
            controller.save_nodes(nodes)
    assert controller.save_nodes([{'host': 'gpu-1', 'user': 'opc', 'port': 2222}]) == [
        {'host': 'gpu-1', 'user': 'opc', 'port': 2222}]


def test_private_key_permissions_and_validation(tmp_path):
    controller = Controller(tmp_path)
    with pytest.raises(ValueError):
        controller.save_key('not a key')
    controller.save_key('-----BEGIN OPENSSH PRIVATE KEY-----\nexample\n-----END OPENSSH PRIVATE KEY-----\n')
    assert (tmp_path / 'controller_key').stat().st_mode & 0o777 == 0o600


def test_dry_run_creates_persistent_reports_and_uses_configured_ssh(tmp_path):
    controller = Controller(tmp_path)
    controller.save_nodes([{'host': 'gpu-1', 'user': 'opc', 'port': 2222}])
    job = controller.start_run({'sku': 'gb300', 'level': 'basic', 'nodes': ['gpu-1'],
                                'tests': ['nvidia_smi'], 'dry_run': True, 'title': 'Baseline pass'})
    deadline = time.monotonic() + 20
    while job['id'] in controller.active and time.monotonic() < deadline:
        time.sleep(0.05)
    saved = controller.job(job['id'])
    assert saved['title'] == 'Baseline pass'
    assert controller.save_title(job['id'], 'Renamed baseline')['title'] == 'Renamed baseline'
    assert saved['status'] == 'completed'
    directory = tmp_path / job['id']
    assert 'Port 2222' in (directory / 'ssh_config').read_text()
    assert 'User opc' in (directory / 'ssh_config').read_text()
    assert '[dry-run]' in (directory / 'run.log').read_text()
    assert (directory / 'output' / f"results-{job['id']}.json").exists()
    assert (directory / 'output' / f"results-{job['id']}.md").exists()
    assert not (directory / 'output' / 'results.json').exists()
    assert not (directory / 'output' / 'results.md').exists()
    assert (directory / 'output' / f"results-{job['id']}.pdf").exists()
    assert Controller(tmp_path).jobs()[0]['id'] == job['id']


def test_progress_reports_log_tail_and_elapsed_time(tmp_path):
    controller = Controller(tmp_path)
    controller.save_nodes([{'host': 'gpu-1'}])
    job = controller.start_run({'sku': 'gb300', 'level': 'basic', 'nodes': ['gpu-1'],
                                'tests': ['nvidia_smi'], 'dry_run': True})
    deadline = time.monotonic() + 20
    while job['id'] in controller.active and time.monotonic() < deadline:
        time.sleep(0.05)
    progress = controller.progress(job['id'])
    assert progress['job']['status'] == 'completed'
    assert progress['elapsed_seconds'] >= 0
    assert progress['log_bytes'] > 0
    assert any('dry-run' in line for line in progress['last_lines'])
    assert progress['active'] is False


@pytest.mark.parametrize('legacy', [False, True])
def test_report_endpoints_read_current_and_legacy_files(tmp_path, legacy):
    from gputest.core import Result
    from gputest.reporting import write_json, write_markdown, write_pdf

    controller = Controller(tmp_path)
    ids = ['a' * 32, 'b' * 32]
    for job_id in ids:
        directory = controller.job_dir(job_id)
        output = directory / 'output'
        output.mkdir(parents=True)
        controller.write_json(directory / 'job.json', {'id': job_id, 'status': 'completed'})
        results = [Result('example', 'PASS', 'ok')]
        json_path = write_json(results, {'run_id': job_id}, output)
        md_path = write_markdown(results, {'run_id': job_id}, output)
        pdf_path = write_pdf(results, {'run_id': job_id}, output)
        if legacy:
            json_path.rename(output / 'results.json')
            md_path.rename(output / 'results.md')
            pdf_path.rename(output / 'results.pdf')

    handler = object.__new__(api_server.make_handler(controller))
    sent = []
    handler.send_data = lambda data, content_type=None, status=200: sent.append((data, status))
    for url in (f'/api/runs/{ids[0]}', f'/api/runs/{ids[0]}/markdown', f'/api/runs/{ids[0]}/pdf',
                f'/api/compare/pdf?ids={ids[0]},{ids[1]}'):
        handler.path = url
        handler.do_GET()
        data, status = sent.pop()
        assert status == 200
        if url.endswith(ids[0]):
            assert data['result']['checks'][0]['name'] == 'example'
        elif url.endswith('/markdown'):
            assert b'example' in data
        else:
            assert data.startswith(b'%PDF')


def test_run_requires_registered_checks_and_configured_nodes(tmp_path):
    controller = Controller(tmp_path)
    controller.save_nodes([{'host': 'gpu-1'}])
    data = {'sku': 'gb300', 'level': 'basic', 'nodes': ['gpu-1'], 'tests': ['nvidia_smi']}
    with pytest.raises(ValueError):
        controller.start_run({**data, 'tests': ['not_a_check']})
    with pytest.raises(ValueError):
        controller.start_run({**data, 'nodes': []})
    with pytest.raises(ValueError):
        controller.start_run({**data, 'nodes': ['gpu-2']})
    with pytest.raises(ValueError):
        controller.start_run({**data, 'nodes': ['gpu-1', 'gpu-1']})
    with pytest.raises(ValueError):
        controller.job_dir('../nodes.json')


def test_run_reports_missing_tools_configuration(tmp_path, monkeypatch):
    controller = Controller(tmp_path)
    controller.save_nodes([{'host': 'gpu-1'}])
    monkeypatch.setattr(controller, 'catalog', lambda: {
        'skus': ['gb300'], 'levels': {'basic': ['nvidia_smi']},
        'checks': [{'name': 'nvidia_smi'}],
    })
    monkeypatch.setattr(api_server, 'load_config', lambda *args, **kwargs: {
        'skus': {'gb300': {}},
    })
    with pytest.raises(ValueError, match='missing tools'):
        controller.start_run({'sku': 'gb300', 'level': 'basic', 'nodes': ['gpu-1']})


def test_discover_persists_probe_commands_and_outputs(tmp_path, monkeypatch):
    controller = Controller(tmp_path)
    controller.save_nodes([{'host': 'gpu-1', 'user': 'opc'}])
    controller.save_key('-----BEGIN OPENSSH PRIVATE KEY-----\nexample\n-----END OPENSSH PRIVATE KEY-----\n')
    responses = [SimpleNamespace(stdout='NVIDIA B300\n', stderr='', returncode=0),
                 SimpleNamespace(stdout='ubuntu\n', stderr='', returncode=0),
                 SimpleNamespace(stdout='{"rdmaFabricData":{"planes":4}}\n', stderr='', returncode=0)]
    monkeypatch.setattr(api_server.subprocess, 'run', lambda *args, **kwargs: responses.pop(0))
    result = controller.discover_nodes(['gpu-1'])
    log = '\n'.join(result['log'])
    assert 'discover start host=gpu-1' in log
    assert 'nvidia-smi' in log
    assert 'rc=0' in log
    assert 'NVIDIA B300' in (tmp_path / 'controller.log').read_text()
