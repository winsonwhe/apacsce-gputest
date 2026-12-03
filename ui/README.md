# gputest control center

Start the controller from the repository root:

```bash
python3 -m gputest.api_server --port 8080
```

The service listens only on `127.0.0.1` by default. For a direct bastion preview on its public address, bind all interfaces explicitly:

```bash
python3 -m gputest.api_server --host 0.0.0.0 --port 8080
```

Then open `http://<bastion-public-ip>:8080` after allowing TCP/8080 in the cloud security list and the host firewall. This is plain HTTP and has no account system, so restrict the source IPs to your office/VPN whenever possible. For production, put it behind HTTPS and an IP allowlist or VPN. The controller provides powerful SSH execution and private-key upload; it must not be exposed to the whole Internet.

Use **GPU nodes** to save SSH targets and optionally upload or paste a dedicated unencrypted private key. The key is saved in `results/controller/controller_key` with mode `0600`; back up and protect the controller state directory accordingly. Alternatively use the controller process's SSH agent. The controller must already trust each node's host key; establish trust out of band. Each run uses a private SSH configuration and the saved port, user and identity for controller-to-node connections. For peer-to-peer access, run `setup-ssh --private-key results/controller/controller_key` to install the same identity as `~/.ssh/id_rsa` on every selected GPU node; the UI does not perform this bootstrap automatically.

Use **New test run** to select the SKU, configured level, individual checks and targets. Runs from the UI always use real execution on the selected nodes. Jobs, logs, configuration snapshots and reports are retained under `results/controller/`; pass `--state-dir` to change that location. A browser can reopen an existing run while the controller is running. If the controller exits during a run, the job is reported as interrupted after restart; the child process may continue and must be checked separately.

While a run is active, open its detail page to see the live log and progress telemetry. The controller also exposes the same data as JSON:

```sh
curl -s http://127.0.0.1:8080/api/runs
curl -s http://127.0.0.1:8080/api/runs/<run-id>/progress
curl -s http://127.0.0.1:8080/api/runs/<run-id>
```

The progress response includes `job.status`, `elapsed_seconds`, `log_bytes`, `last_output_at`, `last_lines`, and whether the controller still has the job active. If elapsed time keeps increasing while `last_output_at` is unchanged, inspect the last lines and raw command output; a long-running GPU or SSH command may simply be producing no output.

Hardware discovery, connection testing, remote installation/update, run cancellation and a live Markdown renderer are not yet implemented. Reports are available as plain Markdown and raw command output. The current `install.sh` is interactive and manages SSH and multiple nodes itself; it must be adapted before it can safely run as a web job.
