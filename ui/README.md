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

Use **New test run** as a five-step wizard: enter the run and nodes, save and distribute a dedicated private key, detect the GPU/OS/network, choose Basic or Extended, then review and start. Each step is a separate page in the wizard and the next step stays locked until the current step is complete. The UI resolves the image family and depth to the backend profile (`ubuntu_basic`, `ubuntu_extended`, `custom_image_basic`, or `custom_image_extended`). The key is saved in `results/controller/controller_key` with mode `0600` and is installed remotely as `~/.ssh/id_rsa`; use a dedicated cluster key.

Runs from the UI always use real execution on the selected nodes. Jobs, logs, configuration snapshots and JSON/Markdown/PDF reports are retained under `results/controller/`; pass `--state-dir` to change that location. Run history compares concrete check metrics and thresholds, and each completed run has a printable PDF link. A browser can reopen an existing run while the controller is running. If the controller exits during a run, the job is reported as interrupted after restart; the child process may continue and must be checked separately.

While a run is active, open its detail page to see the live log and progress telemetry. The controller also exposes the same data as JSON:

```sh
curl -s http://127.0.0.1:8080/api/runs
curl -s http://127.0.0.1:8080/api/runs/<run-id>/progress
curl -s http://127.0.0.1:8080/api/runs/<run-id>
```

The progress response includes `job.status`, `elapsed_seconds`, `log_bytes`, `last_output_at`, `last_lines`, and whether the controller still has the job active. If elapsed time keeps increasing while `last_output_at` is unchanged, inspect the last lines and raw command output; a long-running GPU or SSH command may simply be producing no output.

Hardware discovery, connection testing, remote installation/update, run cancellation and a live Markdown renderer are not yet implemented. Reports are available as plain Markdown and raw command output. The current `install.sh` is interactive and manages SSH and multiple nodes itself; it must be adapted before it can safely run as a web job.

## Offline report comparison

Open `ui/offline-report.html` directly in a modern browser, with no controller or network connection. Upload up to three Markdown reports to compare status distributions and inspect individual check details. Files are processed locally in the browser. Older Markdown reports are supported using their summary and included detail; their raw output may be truncated. Newly generated reports embed structured results and recorded command outputs, so a single Markdown file can be inspected offline. Reports can contain command output and other sensitive operational data; share them accordingly.

Completed runs include a per-node test environment snapshot in JSON and Markdown. The snapshot records operating system, kernel, CPU, memory, GPU VBIOS, NIC firmware (from `ethtool -i <interface>`) and the NCCL package version when available, plus the environment-related checks selected by the run. NCCL package version may differ from the library loaded by a workload. Basic and Extended profiles can select different inventory checks; unavailable and unselected data are identified. The Run history detail and offline report show the snapshot separately. Older reports do not contain a snapshot.
