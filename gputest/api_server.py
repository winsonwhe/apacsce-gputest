"""Local-only HTTP controller for the gputest UI.

Use a trusted reverse proxy for remote access. Jobs call the existing CLI and
keep their configuration, output and reports under the controller state folder.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import yaml

import gputest.checks  # noqa: F401
from gputest.core import get_registry, load_config
from gputest.reporting import comparison_pdf, existing_report_path

ROOT = Path(__file__).resolve().parent.parent
UI_ROOT = ROOT / 'ui'
HOST_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:%-]*$')
USER_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]*$')
ID_RE = re.compile(r'^[0-9a-f]{32}$')
MAX_BODY = 128 * 1024
TITLE_MAX = 120


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


class Controller:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.Lock()
        self.active = set()

    def log_command(self, message):
        """Append controller-side diagnostics without exposing secrets."""
        path = self.root / 'controller.log'
        with self.lock:
            with path.open('a', encoding='utf-8') as stream:
                stream.write(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {message}\n')

    def log_tail(self, lines=200):
        try:
            return (self.root / 'controller.log').read_text(errors='replace').splitlines()[-lines:]
        except OSError:
            return []

    def nodes(self):
        return read_json(self.root / 'nodes.json', [])

    def save_nodes(self, entries):
        if not isinstance(entries, list) or len(entries) > 256:
            raise ValueError('nodes must be a list of at most 256 entries')
        clean, hosts = [], set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise TypeError('invalid node')
            host = str(entry.get('host', '')).strip()
            user = str(entry.get('user', '')).strip()
            port = entry.get('port', 22)
            if not HOST_RE.fullmatch(host) or host in hosts:
                raise ValueError(f'invalid or duplicate host: {host}')
            if user and not USER_RE.fullmatch(user):
                raise ValueError(f'invalid SSH user: {user}')
            if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
                raise ValueError('port must be between 1 and 65535')
            hosts.add(host)
            clean.append({'host': host, 'user': user, 'port': port})
        self.write_json(self.root / 'nodes.json', clean)
        return clean

    @staticmethod
    def write_json(path, value):
        temp = path.with_name(path.name + '.tmp')
        temp.write_text(json.dumps(value, indent=2) + '\n')
        os.replace(temp, path)

    def catalog(self):
        # Keep the catalog authoritative: levels and SKU-specific selections come
        # from the merged backend configuration, never from the browser.
        sku_files = sorted((ROOT / 'config' / 'skus').glob('*.yaml'))
        config = load_config(ROOT / 'config', sku=sku_files[0].stem) if sku_files else load_config(ROOT / 'config')
        skus = [p.stem for p in sku_files]
        checks = []
        for check in get_registry():
            item = {k: check[k] for k in ('name', 'category', 'skus', 'multi_host')}
            item['levels'] = {
                sku: {level: config['levels'].get(f'{sku}_{level}', config['levels'].get(level, []))
                      for level in ('ubuntu_basic', 'ubuntu_extended', 'custom_image_basic', 'custom_image_extended')}
                for sku in skus
            }
            checks.append(item)
        level_options = ['ubuntu_basic', 'ubuntu_extended', 'custom_image_basic', 'custom_image_extended']
        return {'levels': config['levels'], 'level_options': level_options, 'skus': skus, 'checks': checks}

    @staticmethod
    def configured_tests(catalog, sku, level):
        levels = catalog['levels']
        return list(levels.get(f'{sku}_{level}', levels.get(level, [])))

    def job_dir(self, job_id):
        if not ID_RE.fullmatch(job_id):
            raise ValueError('invalid run ID')
        return self.root / job_id

    def jobs(self):
        result = []
        for path in self.root.glob('*/job.json'):
            job = read_json(path, None)
            if isinstance(job, dict):
                if job.get('status') in ('created', 'running') and job.get('id') not in self.active:
                    job['status'] = 'interrupted'
                result.append(job)
        return sorted(result, key=lambda j: j['created_at'], reverse=True)

    def job(self, job_id):
        job = read_json(self.job_dir(job_id) / 'job.json', None)
        if job and job['status'] in ('created', 'running') and job_id not in self.active:
            job['status'] = 'interrupted'
        return job

    def progress(self, job_id, tail_lines=20):
        """Return lightweight progress telemetry while a run is executing."""
        directory = self.job_dir(job_id)
        job = self.job(job_id)
        if not job:
            return None
        log_path = directory / 'run.log'
        log_size = 0
        last_output_at = None
        tail = []
        try:
            stat = log_path.stat()
            log_size = stat.st_size
            last_output_at = stat.st_mtime
            with log_path.open(errors='replace') as stream:
                tail = stream.readlines()[-tail_lines:]
        except OSError:
            pass
        started_at = job.get('started_at', job.get('created_at'))
        now = time.time()
        return {
            'job': job,
            'elapsed_seconds': max(0, now - started_at) if started_at else None,
            'log_bytes': log_size,
            'last_output_at': last_output_at,
            'last_lines': [line.rstrip('\n') for line in tail],
            'active': job_id in self.active,
            'check_progress': read_json(directory / 'output' / 'progress.json', None),
        }

    def start_run(self, data):
        catalog = self.catalog()
        sku, level = data.get('sku'), data.get('level')
        os_family = data.get('os_family')
        if os_family is not None and os_family not in ('ubuntu', 'custom'):
            raise ValueError('invalid OS family')
        if os_family in ('ubuntu', 'custom') and level in ('basic', 'extended'):
            level = 'ubuntu_' + level if os_family == 'ubuntu' else 'custom_image_' + level
        if sku not in catalog['skus'] or level not in catalog['levels']:
            raise ValueError('unknown SKU or level')
        tests = self.configured_tests(catalog, sku, level)
        if not tests:
            raise ValueError('no checks configured for this SKU and level')
        requested_tests = data.get('tests')
        known = {c['name'] for c in catalog['checks']}
        if requested_tests is not None and (
            not isinstance(requested_tests, list)
            or any(not isinstance(test, str) or test not in known for test in requested_tests)
        ):
            raise ValueError('unknown registered check')
        hosts = data.get('nodes')
        if not isinstance(hosts, list) or not hosts or any(not isinstance(h, str) for h in hosts):
            raise ValueError('select at least one configured node')
        selected = [n for n in self.nodes() if n['host'] in hosts]
        if len(hosts) != len(set(hosts)) or len(selected) != len(hosts):
            raise ValueError('unknown or duplicate node')
        network = data.get('network_mode', 'auto')
        if network not in ('auto', 'single_plane', 'multiplanar'):
            raise ValueError('invalid network mode')
        for flag in ('dry_run', 'mock'):
            if not isinstance(data.get(flag, False), bool):
                raise TypeError(f'{flag} must be boolean')
        title = str(data.get('title', '')).strip()
        if len(title) > TITLE_MAX:
            raise ValueError(f'title must be at most {TITLE_MAX} characters')
        job_id = uuid.uuid4().hex
        directory = self.job_dir(job_id)
        directory.mkdir(mode=0o700)
        # A job-specific SSH configuration carries the controller's key and port
        # without changing global SSH settings or bypassing host-key validation.
        key = self.root / 'controller_key'
        config_lines = []
        for node in selected:
            config_lines.extend([f"Host {node['host']}", f"  HostName {node['host']}",
                                 f"  Port {node['port']}"])
            if node['user']:
                config_lines.append(f"  User {node['user']}")
        if key.exists():
            config_lines.extend(['Host *', f'  IdentityFile "{key}"', '  IdentitiesOnly yes'])
        ssh_config = directory / 'ssh_config'
        ssh_config.write_text('\n'.join(config_lines) + '\n')
        ssh_wrapper = directory / 'ssh'
        ssh_wrapper.write_text('#!/bin/sh\nexec ssh -F ' + shlex.quote(str(ssh_config)) + ' "$@"\n')
        ssh_wrapper.chmod(0o700)
        config = load_config(ROOT / 'config', sku=sku)
        tools = config.get('tools')
        if not isinstance(tools, dict):
            raise ValueError('configuration is missing tools; deploy config/tools/default.yaml')
        tools['ssh'] = str(ssh_wrapper)
        # The CLI accepts modular directories only. Store a job-local snapshot
        # with the merged base and selected SKU fragment.
        config_path = directory / 'config'
        (config_path / 'skus').mkdir(parents=True)
        base_config = dict(config)
        sku_config = base_config.pop('skus')[sku]
        for key in ('_config_source', '_environment', '_sku'):
            base_config.pop(key, None)
        (config_path / 'base.yaml').write_text(yaml.safe_dump(base_config))
        (config_path / 'skus' / f'{sku}.yaml').write_text(
            yaml.safe_dump({'skus': {sku: sku_config}}))
        (config_path / 'manifest.yaml').write_text('default_environment: default\ndefault_tools: default\n')
        (config_path / 'environments').mkdir()
        (config_path / 'tools').mkdir()
        (config_path / 'environments' / 'default.yaml').write_text('{}\n')
        (config_path / 'tools' / 'default.yaml').write_text('{}\n')
        cmd = [sys.executable, '-u', '-m', 'gputest.cli', 'run', '--config', str(config_path),
               '--sku', sku, '--level', level, '--tests', ','.join(tests), '--nodes', ','.join(hosts),
               '--network-mode', network, '--output-dir', str(directory / 'output')]
        for flag in ('dry_run', 'mock'):
            if data.get(flag, False):
                cmd.append('--' + flag.replace('_', '-'))
        job = {'id': job_id, 'status': 'created', 'created_at': time.time(), 'sku': sku,
               'level': level, 'os_family': os_family or ('custom' if level.startswith('custom_image_') else 'ubuntu'),
               'network_mode': network, 'title': title or f'{sku} {level} test', 'nodes': hosts, 'tests': tests, 'dry_run': data.get('dry_run', False),
               'mock': data.get('mock', False)}
        self.write_json(directory / 'job.json', job)
        with self.lock:
            self.active.add(job_id)
        threading.Thread(target=self._execute, args=(directory, job, cmd), daemon=True).start()
        return job

    def _execute(self, directory, job, cmd):
        job['status'] = 'running'
        job['started_at'] = time.time()
        self.write_json(directory / 'job.json', job)
        try:
            with (directory / 'run.log').open('w') as log:
                result = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, check=False)
            job['returncode'] = result.returncode
            job['status'] = 'completed' if result.returncode == 0 else 'failed'
        except OSError as exc:
            job['status'] = 'failed'
            job['error'] = str(exc)
        job['finished_at'] = time.time()
        self.write_json(directory / 'job.json', job)
        with self.lock:
            self.active.discard(job['id'])

    def save_title(self, job_id, title):
        if not isinstance(title, str):
            raise TypeError('title must be a string')
        title = title.strip()
        if not title or len(title) > TITLE_MAX:
            raise ValueError(f'title must be between 1 and {TITLE_MAX} characters')
        directory = self.job_dir(job_id)
        job = read_json(directory / 'job.json', None)
        if not isinstance(job, dict):
            raise TypeError('run not found')
        job['title'] = title
        self.write_json(directory / 'job.json', job)
        return job

    def save_key(self, key):
        if not isinstance(key, str) or not key.startswith(('-----BEGIN OPENSSH PRIVATE KEY-----',
                                                            '-----BEGIN RSA PRIVATE KEY-----',
                                                            '-----BEGIN EC PRIVATE KEY-----',
                                                            '-----BEGIN PRIVATE KEY-----')):
            raise ValueError('expected an OpenSSH or PEM private key')
        path = self.root / 'controller_key'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'w') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(key)

    def setup_ssh(self, hosts):
        if not isinstance(hosts, list) or not hosts or len(hosts) != len(set(hosts)):
            raise ValueError('select one or more unique nodes')
        selected = [n for n in self.nodes() if n['host'] in hosts]
        if len(selected) != len(hosts):
            raise ValueError('unknown node')
        key = self.root / 'controller_key'
        if not key.exists():
            raise ValueError('upload a private key before preparing nodes')
        targets = []
        for node in selected:
            target = f"{node['user']}@{node['host']}" if node['user'] else node['host']
            if node['port'] != 22:
                target += f":{node['port']}"
            targets.append(target)
        cmd = [sys.executable, '-m', 'gputest.cli', 'setup-ssh', '--nodes', ','.join(targets),
               '--private-key', str(key)]
        self.log_command(f'setup-ssh start hosts={",".join(hosts)}: $ {shlex.join(cmd)}')
        result = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
        self.log_command(f'setup-ssh end rc={result.returncode}: {(result.stdout + result.stderr)[-2000:]}')
        return {'ok': result.returncode == 0, 'returncode': result.returncode,
                'output': (result.stdout + result.stderr)[-12000:]}

    def discover_node(self, host):
        selected = next((n for n in self.nodes() if n['host'] == host), None)
        if not selected:
            raise ValueError('unknown node')
        key = self.root / 'controller_key'
        if not key.exists():
            raise ValueError('upload a private key before detection')
        target = f"{selected['user']}@{host}" if selected['user'] else host
        ssh = ['ssh', '-i', str(key), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
        if selected['port'] != 22:
            ssh += ['-p', str(selected['port'])]
        def probe(command):
            display = shlex.join(ssh + [target, command])
            self.log_command(f'discover start host={host}: $ {display}')
            try:
                result = subprocess.run(ssh + [target, command], cwd=ROOT, text=True,
                                        capture_output=True, check=False)
            except OSError as exc:
                self.log_command(f'discover error host={host}: {exc}')
                raise
            output = (result.stdout + result.stderr).strip()
            self.log_command(f'discover end host={host} rc={result.returncode}: {output[-2000:]}')
            return result.stdout.strip(), result.returncode
        gpu, gpu_rc = probe("nvidia-smi --query-gpu=name --format=csv,noheader | head -1")
        os_text, os_rc = probe(". /etc/os-release; printf '%s\\n' \"$ID\"")
        imds, imds_rc = probe("curl -fsSL --max-time 3 -H 'Authorization: Bearer Oracle' http://169.254.169.254/opc/v2/host")
        mode = None
        if imds_rc == 0:
            try:
                planes = json.loads(imds).get('rdmaFabricData', {}).get('planes')
                mode = 'multiplanar' if planes == 4 else 'single_plane' if planes in (None, 1) else None
            except json.JSONDecodeError:
                pass
        return {'host': host, 'gpu_name': gpu, 'os_id': os_text, 'network_mode': mode,
                'errors': [name for name, rc in (('gpu', gpu_rc), ('os', os_rc), ('network', imds_rc)) if rc]}

    def discover_nodes(self, hosts):
        if not isinstance(hosts, list) or not hosts:
            raise ValueError('select one or more nodes')
        self.log_command(f'discover request hosts={",".join(hosts)}')
        results = [self.discover_node(host) for host in hosts]
        fields = ('gpu_name', 'os_id', 'network_mode')
        mismatches = {field: sorted({item.get(field) for item in results})
                      for field in fields if len({item.get(field) for item in results}) > 1}
        return {'nodes': results, 'consistent': not mismatches, 'mismatches': mismatches,
                'detected': results[0], 'log': self.log_tail()}


def make_handler(controller):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def send_data(self, data, content_type='application/json; charset=utf-8', status=200):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlsplit(self.path).path
            try:
                if path == '/api/health':
                    self.send_data({'status': 'ok'})
                elif path == '/api/nodes':
                    self.send_data({'nodes': controller.nodes()})
                elif path == '/api/checks':
                    self.send_data(controller.catalog())
                elif path == '/api/log':
                    self.send_data({'lines': controller.log_tail()})
                elif path == '/api/runs':
                    self.send_data({'runs': controller.jobs()})
                elif path == '/api/compare/pdf':
                    from urllib.parse import parse_qs
                    ids = parse_qs(urlsplit(self.path).query).get('ids', [''])[0].split(',')
                    if not 2 <= len(ids) <= 3 or any(not ID_RE.fullmatch(item) for item in ids):
                        self.send_data({'error': 'select 2 or 3 valid runs'}, status=400)
                    else:
                        payloads = []
                        for run_id in ids:
                            directory = controller.job_dir(run_id)
                            job = controller.job(run_id)
                            result = read_json(existing_report_path(directory / 'output', 'json'), None)
                            if not job or not isinstance(result, dict):
                                raise ValueError('run result not available')
                            payloads.append({**result, 'title': job.get('title') or run_id[:12]})
                        self.send_data(comparison_pdf(payloads), 'application/pdf')
                elif path.startswith('/api/runs/'):
                    parts = path.split('/')
                    directory = controller.job_dir(parts[3])
                    job = controller.job(parts[3])
                    if not job:
                        self.send_data({'error': 'run not found'}, status=404)
                    elif len(parts) == 4:
                        self.send_data({'job': job, 'result': read_json(existing_report_path(directory / 'output', 'json'), None),
                                        'log': (directory / 'run.log').read_text(errors='replace') if (directory / 'run.log').exists() else ''})
                    elif len(parts) == 5 and parts[4] == 'progress':
                        self.send_data(controller.progress(parts[3]))
                    elif len(parts) == 5 and parts[4] == 'markdown':
                        report = existing_report_path(directory / 'output', 'md')
                        self.send_data(report.read_bytes(), 'text/plain; charset=utf-8') if report.exists() else self.send_data({'error': 'report not available'}, status=404)
                    elif len(parts) == 5 and parts[4] == 'pdf':
                        report = existing_report_path(directory / 'output', 'pdf')
                        if report.exists():
                            self.send_data(report.read_bytes(), 'application/pdf')
                        else:
                            self.send_data({'error': 'PDF report not available'}, status=404)
                    elif len(parts) == 5 and parts[4] == 'raw':
                        from urllib.parse import parse_qs
                        raw = parse_qs(urlsplit(self.path).query).get('file', [''])[0]
                        output = (directory / 'output').resolve()
                        candidate = (output / raw).resolve()
                        if raw and candidate.is_relative_to(output) and candidate.is_file():
                            self.send_data(candidate.read_bytes(), 'text/plain; charset=utf-8')
                        else:
                            self.send_data({'error': 'raw output not found'}, status=404)
                    else:
                        self.send_data({'error': 'not found'}, status=404)
                elif path in ('/', '/index.html', '/styles.css', '/app.js'):
                    file = UI_ROOT / ('index.html' if path == '/' else path[1:])
                    kind = 'text/html' if file.suffix == '.html' else 'text/css' if file.suffix == '.css' else 'text/javascript'
                    self.send_data(file.read_bytes(), kind + '; charset=utf-8')
                else:
                    self.send_data({'error': 'not found'}, status=404)
            except (ValueError, OSError) as exc:
                self.send_data({'error': str(exc)}, status=400)

        def do_POST(self):
            try:
                origin = self.headers.get('Origin')
                if origin and urlsplit(origin).netloc != self.headers.get('Host'):
                    self.send_data({'error': 'cross-origin request rejected'}, status=403)
                    return
                if self.headers.get_content_type() != 'application/json':
                    raise ValueError('Content-Type must be application/json')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    raise ValueError('invalid request size')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise TypeError('expected a JSON object')
                path = urlsplit(self.path).path
                if path == '/api/nodes':
                    self.send_data({'nodes': controller.save_nodes(payload.get('nodes'))})
                elif path == '/api/ssh-key':
                    controller.save_key(payload.get('private_key'))
                    self.send_data({'status': 'stored'})
                elif path == '/api/setup-ssh':
                    self.send_data(controller.setup_ssh(payload.get('nodes')))
                elif path == '/api/discover':
                    hosts = payload.get('nodes')
                    self.send_data(controller.discover_nodes(hosts if hosts is not None else [payload.get('node')]))
                elif path == '/api/runs':
                    self.send_data({'job': controller.start_run(payload)}, status=202)
                elif path.startswith('/api/runs/') and path.count('/') == 3:
                    self.send_data({'job': controller.save_title(path.split('/')[3], payload.get('title'))})
                else:
                    self.send_data({'error': 'not found'}, status=404)
            except (ValueError, TypeError, OSError) as exc:
                self.send_data({'error': str(exc)}, status=400)
    return Handler


def main():
    parser = argparse.ArgumentParser(description='Serve the gputest control center on localhost')
    parser.add_argument('--host', default='127.0.0.1',
                        help='Listen address; use 0.0.0.0 only behind a firewall or trusted network')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--state-dir', default=str(ROOT / 'results' / 'controller'))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    server = ThreadingHTTPServer((args.host, args.port), make_handler(Controller(args.state_dir)))
    display_host = '127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host
    print(f'gputest controller listening on http://{display_host}:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
