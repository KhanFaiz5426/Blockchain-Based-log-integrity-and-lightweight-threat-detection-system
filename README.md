# AegisChain — Blockchain Log Integrity

A Windows-oriented security tool that collects Windows Security event logs, cryptographically hashes them, and anchors their integrity to an Ethereum blockchain. A Flask dashboard provides baseline creation, on-demand verification, real-time monitoring, and an audit trail of every operation.

## Overview

AegisChain builds a **trusted baseline**: each snapshot of log events is reduced to a single Merkle root hash, which is written to a Solidity smart contract on a local Ganache node. Any later modification to a log event changes its hash and breaks the recomputed Merkle root, so tampering becomes detectable even if the local snapshot file is edited.

```
Windows Security Log
        │  Get-WinEvent (PowerShell)
        ▼
┌────────────────────┐   ┌──────────────┐   ┌───────────────┐   ┌──────────────┐
│  Event Collector   │──▶│  Normalizer  │──▶│  Hashing Eng. │──▶│  Merkle Tree │
└────────────────────┘   └──────────────┘   └───────────────┘   └──────────────┘
                                                                         │
                                                                         ▼
                                                               ┌──────────────────┐
                                                               │  Snapshot (JSON) │── local persistence
                                                               └──────────────────┘
                                                                         │ Merkle root
                                                                         ▼
                                                               ┌──────────────────┐
                                                               │  LogIntegrity.sol│
                                                               │  (Ganache / Web3)│
                                                               └──────────────────┘
```

## Important: run as Administrator

Reading the Windows **Security** event log requires elevated rights. A non-elevated process receives the misleading message *"No events were found that match the specified selection criteria"* even when the log is full.

Therefore:

- Start the dashboard from a terminal opened with **Run as Administrator**.
- Run the CLI immediately after opening the same kind of elevated terminal.

If the app cannot read the log, it now **refuses to create a baseline** and shows an *Administrator rights required* message instead of silently anchoring an empty snapshot. It never fabricates a 0-event baseline.

## Features

- **Blockchain-anchored integrity** — the Merkle root of each snapshot is stored on-chain via the `LogIntegrity` contract; verification compares local data against the on-chain anchor.
- **Per-event tamper detection** — recomputes event hashes, rebuilds the Merkle tree, and uses Merkle proofs to identify exactly which records were altered.
- **Real-time monitoring** — detects brute-force logons (5 failures per user in 60 seconds), PowerShell process creation, and Security-log clearing events.
- **Automated baseline scheduler** — re-anchors at 1, 6, or 24 hour intervals, but only when the existing snapshots still verify as secure.
- **Web dashboard** — dark/light themes, live polling, event explorer, collapsible panels, keyboard navigation, and accessible components.
- **Honest failure handling** — distinguishes an unreadable event log, an empty collection window, and an unreachable blockchain node, and explains each in the UI.

## Requirements

- **Windows** (PowerShell `Get-WinEvent`)
- **Python 3.9+**
- **Ganache** listening on `http://127.0.0.1:7545`
- An administrator terminal for reading the Security log
- Python packages listed in `requirements.txt`:
  - `Flask`
  - `web3`
  - `py-solc-x` (installs Solidity `0.8.0` automatically)
  - `cryptography` (needed for the fallback ad-hoc TLS context)

## Installation

```powershell
# From the project root
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# In a separate terminal
ganache
```

## Configuration

| Item | Location | Default |
|---|---|---|
| Blockchain RPC | `backend/blockchain_interface.py` | `http://127.0.0.1:7545` |
| Contract address file | project root | `contract_address.txt` (generated) |
| Snapshot directory | project root | `snapshots/` (generated) |
| Snapshot window / size | `backend/snapshot_manager.py` | last 1 hour, max 100 events |
| Target event IDs | `backend/event_collector.py` | `4624, 4625, 4688, 1102` |
| Brute-force threshold / window | `backend/monitor.py` | 5 attempts / 60 s |
| Monitor poll interval | `backend/monitor.py` | 5 s |
| Scheduler poll interval | `backend/scheduler.py` | 10 s |
| Auto-refresh intervals | `frontend/app.py` | 1 / 6 / 24 hours |
| Dashboard address | `frontend/app.py` | HTTPS `0.0.0.0:5000` |

## Project Structure

```
├── smart_contract/
│   └── LogIntegrity.sol          # Solidity ^0.8.0 contract: (fileName, bytes32 hash)
│
├── backend/                      # Python core (runs on the monitored machine)
│   ├── main.py                   # CLI: setup | snapshot [--allow-empty] | verify | monitor | schedule
│   ├── blockchain_interface.py   # Web3 connection, solc compilation, deploy/attach
│   ├── event_collector.py        # Get-WinEvent queries + access-denied detection
│   ├── normalize.py              # Canonical event fields
│   ├── hashing_engine.py         # SHA-256 hashing
│   ├── merkle_tree.py            # Tree build, proofs, verification
│   ├── snapshot_manager.py       # Snapshot JSON + on-chain anchoring
│   ├── verification_engine.py    # Compare snapshots with blockchain anchors
│   ├── monitor.py                # Brute force / PS exec / log cleared alerts
│   └── scheduler.py              # Periodic verify + snapshot cycle
│
├── frontend/                     # Flask dashboard
│   ├── app.py                    # Routes, APIs, direct backend calls
│   ├── html/                     # base, dashboard, verify, baselines, monitor, activity, settings
│   ├── js/                       # app, dashboard, baselines, monitor, activity, settings + vendor/lucide
│   ├── css/                      # style.css + bundled Inter fonts
│   ├── json/                     # Runtime state (ignored by git)
│   └── certs/                    # Optional local TLS material (ignored by git)
│
├── snapshots/                    # Generated snapshot_*.json files (ignored by git)
├── contract_address.txt          # Deployed contract address (generated, ignored by git)
├── requirements.txt
└── .gitignore
```

## Usage

### CLI (backend)

Open an **administrator** PowerShell in `backend/`:

```powershell
cd backend

# 1. Deploy the contract and save its address
python main.py setup

# 2. Create a baseline snapshot and anchor its Merkle root on-chain
python main.py snapshot

# 3. Verify every snapshot against the blockchain
python main.py verify

# 4. Run the real-time monitor
python main.py monitor

# 5. Run the automated snapshot scheduler
python main.py schedule
```

For local UI/testing only, you can permit an empty baseline explicitly:

```powershell
python main.py snapshot --allow-empty
```

This is not a valid integrity baseline and should not be used outside testing.

### Web dashboard

Open an **administrator** terminal:

```powershell
cd frontend
python app.py
```

Then browse to `https://localhost:5000` and accept the self-signed certificate. If `frontend/certs/` is empty, Flask uses an ad-hoc TLS context (requires `cryptography`).

To generate a locally trusted certificate with `mkcert` (the files are gitignored):

```powershell
cd frontend/certs
mkcert -cert-file localhost-cert.pem -key-file localhost-key.pem localhost 127.0.0.1 ::1
```

Typical workflow:

1. **Create Baseline** (`/baselines`) — deploys the contract if needed and anchors a snapshot.
2. **Verify Logs** (`/verify`) — runs an integrity check and lists any tampered event IDs.
3. **Monitor** (`/monitor`) — start/stop the background monitor and review alerts.
4. **Activity** (`/activity`) — audit timeline and per-command output.
5. **Settings** (`/settings`) — theme and automatic refresh schedule.

`/setup` is an alias for the baselines create flow; `/refresh` opens the refresh tab.

## How It Works

1. **Collect** — `event_collector.py` queries the Security log for `4624`, `4625`, `4688`, and `1102` within the window. It verifies that the log is actually readable before treating an empty result as a real empty window.
2. **Normalize** — only canonical fields are kept, so message formatting changes do not affect hashes.
3. **Hash** — SHA-256 over the canonical JSON of each event.
4. **Merkleize** — a deterministic tree over events sorted by record ID.
5. **Snapshot** — writes `snapshots/snapshot_<timestamp>.json` and stores the root on-chain.
6. **Verify** — reloads each snapshot, rebuilds the tree, compares it with the on-chain root, and re-hashes each event to pinpoint tampering.
7. **Monitor** — continuous alert loop; alerts are persisted to `frontend/json/state.json`.
8. **Schedule** — periodic verify-then-snapshot loop that refuses to snapshot while tampering is detected.

## HTTP Routes

| Route | Method | Purpose |
|---|---|---|
| `/` | GET | Dashboard overview |
| `/verify` | GET/POST | On-demand verification |
| `/baselines` | GET/POST | Create/refresh baselines, scheduler, archive |
| `/setup` | GET/POST | Alias for baseline creation |
| `/refresh` | GET | Baselines view with refresh tab active |
| `/monitor` | GET | Monitor control and alerts |
| `/activity` | GET | Audit timeline and command logs |
| `/settings` | GET | Theme, scheduler, system info |
| `/api/status` | GET | Live state for polling |
| `/api/monitor/start` · `/api/monitor/stop` · `/api/monitor/status` | POST/GET | Control the monitor |
| `/api/refresh` | POST | Manual baseline refresh |
| `/api/scheduler/config` | GET/POST | Read/update refresh interval |
| `/api/snapshots` | GET | Snapshot metadata |
| `/api/events/<snapshot_name>` | GET | Per-event payloads and hashes |

## Verification Model

1. Read `logCounter` from the contract to enumerate anchored snapshots.
2. Fetch each stored `(snapshot_name, root_hash)`.
3. Load the local snapshot; missing or empty files are flagged.
4. Sort stored hashes by record ID and rebuild the Merkle tree.
5. Compare the recomputed root with the on-chain root.
6. Re-hash each normalized event and compare with its stored hash.
7. A run is `SECURE` only when every event re-hashes correctly and the root matches the anchor.

## Monitor Alert Rules

| Event | Condition | Alert |
|---|---|---|
| 4625 | 5+ failures for the same user within 60 s | `Bruteforce-<username>` (ignores SYSTEM / LOCAL SERVICE / NETWORK SERVICE) |
| 4688 | Command line contains `powershell` | Console warning |
| 1102 | Security log cleared | Critical warning |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| *Administrator rights required* | Process is not elevated; Windows cannot read the Security log | Start the terminal with **Run as Administrator** |
| Baseline shows `0` events | Old build hid access errors as an empty window | Update to this version; the app now refuses empty baselines |
| *No events were found* while the log clearly has entries | Non-elevated `Get-WinEvent` returns this misleading error | Run elevated |
| *Failed to connect to Ganache* | Node not running or wrong RPC URL | Start `ganache`; check `GANACHE_URL` |
| Dashboard unreachable | Server not running, or port 5000 already in use | Stop the old process and restart `python app.py` |
| Contract not configured | `contract_address.txt` missing | Run setup or click **Create Baseline** |

## Repository Hygiene

The following are generated at runtime and are **not** committed:

- `snapshots/*.json`
- `contract_address.txt`
- `frontend/json/state.json`
- `frontend/certs/*` (contains a private key)
- `__pycache__/`, virtual environments, logs, and QA artifacts

Only `.gitkeep` placeholders keep the runtime directories in the repository.

## Security Notes

- Treat the deployed contract address as the trusted authority; anyone can deploy their own contract and anchor arbitrary roots.
- Local snapshot files can be edited; the on-chain Merkle root is the source of truth.
- The dashboard's TLS certificate is for local development. Never commit a private key; replace it for any real deployment.
- Ganache is a development chain. For production, point the RPC URL at a real network and fund the owner account.
- Running the dashboard as Administrator grants it broad local rights; run it only on a machine you control.
- The dashboard binds `0.0.0.0:5000` with **no authentication**. Keep it on a trusted local network; do not expose it to the internet or an untrusted LAN.
- Regenerate local TLS certificates instead of reusing any certificate that was ever committed to git.

## License

MIT — see [LICENSE](LICENSE).
