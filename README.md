# Linux System Monitor

A local, browser-based system monitoring dashboard built with Flask, psutil and Chart.js. It is a cleaned, AI-assisted educational prototype derived from the system-monitor project, not production observability software.

## Features

- CPU, memory, disk and network metrics; two-second browser polling with a bounded chart history.
- Top process list by CPU or memory.
- Side-by-side sampling with Linux vmstat/iostat (procps/sysstat) or Windows typeperf when available.
- Read-only, heuristic security checks for local privileges, firewall status, network listeners and other settings. Findings are not a vulnerability audit or proof of safety.

## Start locally

Requires Python 3.10+ and Node.js with npm. From the repository root:

```sh
npm install
python -m venv .venv
# Linux: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
python backend/app.py
```

Open http://127.0.0.1:5000. The chart dependency is installed by npm and copied locally; it is not committed. Linux comparison tools are optional (e.g. procps and sysstat on Debian/Ubuntu).

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests use synthetic data and mocked collectors; no actual monitoring data is stored with this project.

## Privacy and known limitations

Run as a regular user. The app binds only to loopback and has no authentication or production server setup. Do not expose it via a public tunnel, reverse proxy or port forwarding: live results can reveal hostnames, accounts, process names, IP information and local security settings. The program does not modify system settings. Comparison numbers depend on sampling windows and tool availability. Security checks are heuristic and incomplete; an inaccessible check or a score is not proof of protection. Browser charts retain 60 points, not a persistent historical database.

Third-party runtime dependencies are Flask, psutil and Chart.js (installed separately under their own licenses). No university handouts, submitted reports, font files, collected metrics or alternative frontend assets are distributed.
