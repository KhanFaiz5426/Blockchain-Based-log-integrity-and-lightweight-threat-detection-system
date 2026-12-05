# AegisChain – Limitations, Security Gaps and Proposed Improvements

| Document control | |
|---|---|
| **Document type** | Technical reference and security assessment |
| **Project** | AegisChain – Blockchain-Based Log Integrity and Lightweight Threat Detection |
| **Version assessed** | V1 (current repository state) |
| **Assessment date** | 2026-12-05 |
| **Scope** | Backend, smart contract, frontend, configuration, repository hygiene |
| **Status legend** | **Implemented (V1)** = present in source code. **Proposed (V2)** = design recommendation, **NOT YET IMPLEMENTED**. **Unverified** = plausible but not proven by code or test. |

> **Reading rule:** Everything in Sections 1–3 describes what V1 actually does, based on source inspection. Everything in the V2 diagrams and improvement sections is a proposal and is **not implemented**. No benchmark, accuracy figure, or security guarantee in this document is invented; where measurement is absent, it is stated explicitly.

---

## Table of contents

1. [Project overview](#1-project-overview)
2. [Current architecture](#2-current-architecture)
3. [Identified limitations and security gaps](#3-identified-limitations-and-security-gaps)
4. [Proposed solutions](#4-proposed-solutions)
5. [Current vs proposed architecture](#5-current-vs-proposed-architecture)
6. [Prioritized improvement roadmap](#6-prioritized-improvement-roadmap)
7. [Interview preparation](#7-interview-preparation)
8. [Final assessment](#8-final-assessment)
- [Appendix A - Source-code evidence map](#appendix-a---source-code-evidence-map)
- [Appendix B - Verification status and uncertain claims](#appendix-b---verification-status-and-uncertain-claims)
- [Appendix C - Validation performed](#appendix-c---validation-performed)
- [Appendix D - Glossary](#appendix-d---glossary)

---

## 1. Project overview

### 1.1 Original learning objective

AegisChain was built as a learning-oriented prototype to understand, end to end, how the following mechanisms fit together:

- collecting Windows Security events programmatically;
- turning heterogeneous event records into deterministic, hashable data;
- applying SHA-256 per record and a Merkle tree per batch;
- anchoring a compact integrity commitment on a blockchain;
- verifying a local dataset against an on-chain commitment;
- localizing tampering to individual event records with Merkle proofs;
- exposing the workflow through a Flask dashboard;
- adding a small, rule-based threat-detection loop.

The project is intentionally a **single-host, local-development prototype**. It is not a production SIEM, not a decentralized trust network, and not a substitute for a hardened audit pipeline.

### 1.2 What AegisChain currently demonstrates (V1)

| Demonstrated capability | Implementation evidence |
|---|---|
| Windows Security log collection via PowerShell | `backend/event_collector.py` |
| Selection of four Event IDs | `TARGET_EVENT_IDS = [4624, 4625, 4688, 1102]` |
| Deterministic field normalization | `backend/normalize.py` (`FIELDS_TO_KEEP`, canonical JSON) |
| SHA-256 per event | `backend/hashing_engine.py` |
| Merkle tree, proofs, proof verification | `backend/merkle_tree.py` |
| Local JSON snapshot with events, hashes, metadata | `backend/snapshot_manager.py` |
| On-chain anchoring of the Merkle root | `smart_contract/LogIntegrity.sol`, `backend/blockchain_interface.py` |
| Full verification with per-event tamper localization | `backend/verification_engine.py` |
| Rule-based monitoring (brute force, PowerShell, log clear) | `backend/monitor.py` |
| Flask dashboard, REST APIs, scheduler | `frontend/app.py` |
| Refusal to anchor an empty baseline | `snapshot_manager.create_snapshot(..., allow_empty=False)` |

### 1.3 What it does **not** demonstrate

- Continuous, guaranteed collection of every relevant event.
- Protection against tampering that occurs **before** collection.
- A decentralized or production-grade blockchain trust model.
- A hardened, authenticated management interface.
- Measured detection accuracy, false-positive rates, or performance.
- Formal security assurance of the smart contract or application.

---

## 2. Current architecture

### 2.1 V1 workflow (implemented)

```
Event Collection → Normalization → SHA-256 → Merkle Tree → JSON Snapshot → Blockchain Anchoring → Verification
```

**Step-by-step**

1. **Event collection**
   - `event_collector.collect_events()` runs Windows PowerShell `Get-WinEvent` with a `FilterHashtable` over the Security log.
   - Target IDs: `4624` (logon), `4625` (failed logon), `4688` (process creation), `1102` (log cleared).
   - Window: the caller supplies start/end; `snapshot_manager.create_snapshot()` uses the **last hour**.
   - Cap: `max_events=100` from `create_snapshot()`; the PowerShell query also uses `-MaxEvents`.
   - The collector probes readability with `Get-WinEvent -ListLog Security` and raises `EventLogAccessDenied` when the process is not elevated.

2. **Normalization**
   - `normalize.normalize_event()` keeps five fields: `timestamp`, `event_id`, `computer`, `provider`, `record_id`.
   - Serialization is canonical: `json.dumps(..., sort_keys=True, separators=(",", ":"))`.
   - The human-readable `Message` is **not** part of the normalized payload.

3. **Hashing**
   - `hashing_engine.hash_event()` computes SHA-256 over the UTF-8 canonical JSON string.
   - Output is a 64-character lowercase hex digest.

4. **Merkle tree**
   - `merkle_tree.build_merkle_tree()` builds levels bottom-up.
   - Pair hash = `SHA-256(left_hex + right_hex)`.
   - Odd node count duplicates the last node.
   - Empty input returns `SHA-256("")`.
   - Proofs are lists of `{position, hash}`; `verify_merkle_proof()` recomputes the root.

5. **JSON snapshot**
   - `snapshot_manager.save_snapshot()` writes `snapshots/snapshot_<timestamp>.json`.
   - Format:
     ```json
     {
       "metadata": {
         "snapshot_name": "snapshot_2026-12-05T17-22-30",
         "start_time": "...",
         "end_time": "...",
         "event_count": 45,
         "merkle_root": "..."
       },
       "events": {
         "<record_id>": { "normalized": { ... }, "hash": "..." }
       }
     }
     ```

6. **Blockchain anchoring**
   - `snapshot_manager.create_snapshot()` calls `store_log_hash(web3, contract, snapshot_name, bytes.fromhex(merkle_root))`.
   - `LogIntegrity.storeLog(fileName, bytes32 hash)` is `onlyOwner`, increments `logCounter`, stores the entry, and emits `LogStored`.
   - The contract has **no update or delete functions**.

7. **Verification**
   - `verification_engine.verify_snapshot()` reads `logCounter()`.
   - For each `log_id`, it fetches `(snapshot_name, stored_root)`.
   - It loads the local snapshot, extracts entries, sorts by numeric `record_id`, rebuilds the Merkle root from stored hashes, and compares it with the on-chain root.
   - It then re-hashes each normalized event and compares it with the stored hash.
   - On mismatch it generates a Merkle proof and reports original hash, new hash, recomputed root, and proof validity.

### 2.2 What is stored where

| Data | Location | On-chain? | Notes |
|---|---|---|---|
| Raw Windows events | Windows Security log | No | Source of collection |
| Normalized event fields | `snapshots/*.json` | No | Five fields per event |
| Per-event SHA-256 hashes | `snapshots/*.json` | No | Used to rebuild the tree |
| Merkle root | `snapshots/*.json` metadata | **Yes** | `bytes32` in `LogIntegrity.logs` |
| Snapshot name | `snapshots/*.json` metadata | **Yes** | Stored with the root |
| Snapshot start/end time, event count | `snapshots/*.json` metadata | **No** | Not covered by the root |
| Contract address | `contract_address.txt` | No | Local plain-text trust pointer |
| UI state, alerts, command logs | `frontend/json/state.json` | No | Runtime state, mutable |
| TLS certificate/key | `frontend/certs/*` | No | Local development material |
| Owner address, log counter, block timestamp | Ganache / contract storage | **Yes** | Contract state |

### 2.3 Deployment topology (V1)

| Component | Runtime | Exposure |
|---|---|---|
| Flask dashboard | `app.run(host="0.0.0.0", port=5000, debug=False, ssl_context=...)` | LAN-reachable HTTPS |
| Monitor | `python main.py monitor` subprocess | Same user privileges as Flask |
| Blockchain | Ganache at `http://127.0.0.1:7545` | Local RPC |
| Contract compiler | `py-solc-x` downloads Solidity `0.8.0` at runtime | Network dependency |
| Storage | Local filesystem | Local |

---

## 3. Identified limitations and security gaps

### 3.1 Summary table

| ID | Area | Limitation | Severity |
|---|---|---|---|
| L1 | Collection timing | Periodic, windowed snapshots; inter-window tampering and missed events | High |
| L2 | Collection limits | Fixed 1-hour window, 100-event cap, second-resolution snapshot names | Medium |
| L3 | Event coverage | Only four Event IDs and only the Security channel | Medium |
| L4 | Integrity coverage | Only five normalized fields hashed; `Message` and other fields excluded | High |
| L5 | Integrity coverage | Snapshot metadata not covered by the root; silent omission of events without `record_id`; count mismatch | High |
| L6 | Integrity coverage | Legacy snapshot formats cannot be fully re-hashed | Medium |
| L7 | Local storage | Local snapshots can be modified/deleted; no recovery, encryption, backup, or permissions hardening | High |
| L8 | Trust anchor | `contract_address.txt` is unauthenticated and can repoint verification; UI state drives integrity labels | High |
| L9 | Pre-collection | Cannot detect tampering or deletion before collection; first baseline defines trust | High |
| L10 | Completeness | No pagination, backfill, record continuity, or gap detection; no completeness proof | High |
| L11 | Time | Local time vs UTC event timestamps; `.seconds` usage; scheduler time parsing | Medium |
| L12 | Blockchain trust | Ganache is a local dev chain; unlocked owner account; RPC trust; key rotation/audit absent | High |
| L13 | Supply chain | Runtime Solidity download; recompilation on every verification; unpinned dependencies | Medium |
| L14 | App security | No authentication/authorization; binds `0.0.0.0`; monitor runs with app privileges | High |
| L15 | App security | **Confirmed path traversal** in `/api/events/<snapshot_name>` | High |
| L16 | App security | No CSRF protection, rate limiting, security headers, or TLS hardening; unauthenticated state-changing APIs | High |
| L17 | App security | Information disclosure and weak observability/retention | Medium |
| L18 | Correctness | Monitor and scheduler edge cases; cross-process state race | Medium |
| L19 | Testing | No automated tests, CI, accuracy measurement, or performance benchmarks | High |
| L20 | Documentation | Some documentation claims are broader than the implementation | Low |

Severity reflects impact under the **actual V1 deployment** (local/LAN, no auth), not a hypothetical internet-facing deployment. If the dashboard is ever exposed beyond a trusted LAN, L14–L16 become Critical.

### 3.2 Detailed findings

#### L1 — Periodic, windowed collection

**What V1 does**

`snapshot_manager.create_snapshot()` uses:

```python
end_time = datetime.now()
start_time = end_time - timedelta(hours=1)
```

Snapshots are created manually, by the web scheduler (1/6/24-hour intervals), or by the CLI scheduler loop. Collection is not continuous.

**Gap**

- An attacker can modify or delete events **between** snapshots.
- Events outside the 1-hour window are not part of that snapshot.
- If a snapshot is delayed, the integrity gap grows.
- The chain can prove what was collected, not that nothing was missed in between.

#### L2 — Collection limits and snapshot naming

**What V1 does**

- Window hardcoded to one hour.
- `max_events=100` in `create_snapshot()`.
- Snapshot name: `snapshot_` + `%Y-%m-%dT%H-%M-%S` (second resolution).

**Gap**

- More than 100 matching events in the window are silently truncated; there is no pagination or “truncated” flag.
- A second-resolution name can collide when two snapshots are created in the same second (double-click, manual + scheduler, two processes). The later write overwrites the local JSON, while both anchors remain on-chain; verification of the first anchor then loads the overwritten file and reports a mismatch.
- The window and cap are not configurable through a documented setting.

#### L3 — Limited Event ID and channel coverage

**What V1 does**

`TARGET_EVENT_IDS = [4624, 4625, 4688, 1102]`, Security channel only.

**Gap**

Relevant events are excluded, for example:

- `4634` logoff, `4647` user-initiated logoff
- `4648` explicit credential use / runas
- `4672` special privileges assigned
- `4697` service installed, `4698`/`4699` scheduled task created/deleted
- `4720`/`4726` account created/deleted, `4732` group membership change
- `7045` new service (System log)
- PowerShell operational logs (`4103`, `4104`)
- Sysmon events, if deployed

Also, `4688` process creation depends on audit policy; whether command-line auditing is enabled is environment-specific and was **not verified** for the test machine.

#### L4 — Partial event integrity coverage

**What V1 does**

`normalize.FIELDS_TO_KEEP = ["timestamp", "event_id", "computer", "provider", "record_id"]`.

The `Message`, user SID, logon type, process command line, target username, and other fields are **not hashed**.

**Gap**

- A change to an excluded field is undetectable by the Merkle root.
- For threat detection, the most security-relevant content is often in the excluded fields (command line, target account, failure reason).
- The `Message` is used by `monitor.py` for username extraction but is not integrity-protected.

#### L5 — Unprotected metadata and silent omission

**What V1 does**

- `save_snapshot()` hashes event payloads but writes `start_time`, `end_time`, `event_count`, and `snapshot_name` as plain metadata.
- The Merkle root covers only event hashes; metadata is not included in the anchored digest.
- `save_snapshot()` skips any event without `record_id`:
  ```python
  record_id = event.get("record_id") or event.get("RecordId")
  if record_id is None:
      continue
  ```
- `metadata.event_count` uses `len(events_payload)`, while `create_snapshot()` returns `len(events)`.

**Gap**

- An attacker can change timestamps or `event_count` in the JSON without detection.
- Events without a `record_id` are silently dropped; the returned count and metadata count can disagree.
- There is no manifest binding metadata, version, window, and previous root into the anchored value.

#### L6 — Legacy snapshot formats weaken verification

**What V1 does**

`verification_engine.extract_entries()` supports three formats: the current `events` map, an older `hashes` map, and legacy flat dict/list forms. For older formats, `normalized` is `None`.

**Gap**

- When `normalized` is `None`, the engine can only rebuild the root from stored hashes; it cannot re-hash the original event to localize a changed record.
- Backward compatibility is useful, but legacy snapshots provide weaker tamper localization than current ones.

#### L7 — Local snapshot dependency and recovery

**What V1 does**

Full events and per-event hashes are stored in local JSON. The chain stores only the root and snapshot name.

**Gap**

- An attacker with write access can modify or delete local snapshots.
- The chain detects a root mismatch or a missing file, but it **cannot restore** the deleted content.
- There is no encryption at rest, no backup/replication, and no explicit file-permission hardening for `snapshots/`.
- Normalized data can include hostnames and usernames, so local disclosure is a privacy concern.

#### L8 — Trust anchor and UI state integrity

**What V1 does**

- `verification_engine` reads the contract address from `contract_address.txt` and attaches to that contract.
- `frontend/app.py` reads `frontend/json/state.json` and derives snapshot labels such as “Verified” from the **last recorded verification status**, not from a live chain check on each page load.

**Gap**

- `contract_address.txt` is unauthenticated. An attacker who can edit it can point verification at a contract they control, making tampered data appear valid.
- `state.json` is mutable. A stale or forged `SECURE` status can make the UI display “Verified” until the next verification.
- The UI trusts `metadata.event_count` and `metadata.merkle_root` from local JSON for display.

#### L9 — Pre-collection tampering and first-baseline trust

**What V1 does**

Collection starts when a snapshot is created. The first snapshot establishes the initial trusted baseline.

**Gap**

- If an event is modified or deleted before collection, V1 cannot prove the original existed.
- The blockchain cannot prove that an event was **never omitted** before the snapshot.
- The first baseline defines trust; activity before it is outside the integrity guarantee.
- A log clear (`1102`) that occurs while the collector is not running may be missed for alerting, although a later snapshot may capture the absence of events only indirectly.

#### L10 — Collection completeness and gap detection

**What V1 does**

- One `Get-WinEvent` call per snapshot, capped at 100 events.
- No pagination, backfill, watermark, expected-record-ID range, or continuity check.
- No explicit “collection completed” attestation.

**Gap**

- Silent truncation above 100 events.
- Gaps caused by service downtime, disabled audit policy, or log clearing are not detected.
- There is no way to distinguish “no events occurred” from “events were not collected”.
- The collector’s readability probe distinguishes “unreadable” from “empty”, which is a good start, but it does not prove completeness.

#### L11 — Time and clock consistency

**What V1 does**

- Snapshot windows use local `datetime.now()`.
- Event timestamps are parsed from `/Date(ms)/` or ISO into **UTC naive** ISO strings.
- `monitor.py` uses `datetime.now()` and `(now - first).seconds` for the 60-second window.
- The web scheduler stores `next_refresh` as a 12-hour formatted string (`%Y-%m-%d %I:%M %p`) without timezone or seconds.

**Gap**

- Mixing local wall-clock time and UTC event time can shift window boundaries, especially across time zones or DST changes.
- `.seconds` is not `.total_seconds()`; for intervals longer than one day it is incorrect.
- A timezone-less scheduler string is fragile across DST and locale changes.

#### L12 — Blockchain trust assumptions and key management

**What V1 does**

- Ganache at `http://127.0.0.1:7545`.
- `connect_to_blockchain()` uses `web3.eth.accounts[0]` and `web3.eth.default_account`.
- `storeLog` is `onlyOwner`; the owner is the deploying Ganache account.
- The contract is append-only (no update/delete), which is good.

**Gap**

- Ganache is a **local development chain**, not a decentralized or durable trust anchor. Resetting Ganache loses all anchors.
- The owner account is unlocked in Ganache; anyone who can reach the RPC or the local environment may be able to transact as the owner.
- There is no key rotation, multi-signature, HSM/KMS integration, or contract audit.
- `block.timestamp` is miner/validator-controlled and should not be treated as a trusted external timestamp.
- The chain proves integrity relative to the anchor; it does not prove the anchor itself is genuine unless the address/key are independently trusted.

#### L13 — Runtime compiler and dependency supply chain

**What V1 does**

- `compile_contract()` calls `install_solc("0.8.0")` at runtime.
- Verification recompiles the contract on every run.
- `requirements.txt` uses lower bounds (`Flask>=3.0`, `web3>=7.0`, `py-solc-x>=2.0`, `cryptography>=42.0`) without a lockfile or hashes.

**Gap**

- Runtime compiler download is a network and supply-chain dependency; an unavailable or substituted compiler can break verification.
- Recompilation adds latency and repeated work.
- Unpinned dependencies make builds less reproducible.

#### L14 — No authentication or authorization

**What V1 does**

- No `login_required`, session authentication, API keys, or role checks.
- Flask binds `0.0.0.0:5000`.
- Monitor runs as a subprocess with the same privileges as the Flask process.

**Gap**

- Anyone who can reach the port can view events, alerts, command logs, and snapshot metadata.
- Anyone who can reach the port can start/stop the monitor, trigger refresh/redeploy, and change the scheduler.
- If Flask runs elevated (required for Security log reads), the monitor subprocess also runs elevated.

#### L15 — Confirmed path traversal in `/api/events`

**What V1 does**

```python
@app.route("/api/events/<snapshot_name>")
def api_events(snapshot_name):
    target = SNAPSHOT_DIR / f"{snapshot_name}.json"
    ...
    with open(target, "r", encoding="utf-8") as f:
```

There is no validation that `snapshot_name` is a safe filename.

**Confirmed behavior**

A local test using Flask’s test client requested:

```
GET /api/events/..%5C..%5Cprobe
```

The response was `HTTP 200` and returned the contents of `D:\Desktop\My_Projects\probe.json`. URL-encoded backslashes (`%5C`) are decoded by the routing layer and accepted by the string converter; on Windows, `..\..\` escapes `snapshots/`.

**Impact**

Unauthenticated local/LAN read of arbitrary `.json` files accessible to the Flask process. This is a real vulnerability, not a theoretical concern.

#### L16 — Missing application security controls

**What V1 does**

- No CSRF tokens on POST forms/APIs.
- No rate limiting.
- No security headers (CSP, HSTS, `X-Frame-Options`, `X-Content-Type-Options`).
- HTTPS uses a local mkcert certificate or Flask’s ad-hoc context.
- State-changing endpoints (`/api/monitor/start`, `/api/monitor/stop`, `/api/refresh`, `/api/scheduler/config`) have no authorization.

**Gap**

- Cross-site requests can trigger state changes if a user is authenticated in a future version.
- Verification, refresh, and monitor endpoints can be abused for resource exhaustion.
- Without CSP/HSTS and with a self-signed/adhoc certificate, transport and browser protections are weak.
- `/api/refresh` can trigger `run_setup()` and redeploy the contract, changing the trust anchor.

#### L17 — Information disclosure, observability, and retention

**What V1 does**

- `/api/status` returns alerts, `command_logs`, scheduler state, and activity.
- `/api/snapshots` returns rows including the absolute local `path`.
- Monitor stdout/stderr are sent to `DEVNULL`.
- No retention/rotation policy for snapshots or logs.

**Gap**

- Absolute paths, command output, usernames, and event metadata can leak.
- Monitor failures are invisible; there is no health endpoint or structured log.
- Snapshots accumulate indefinitely, and there is no archival policy.

#### L18 — Monitor, scheduler, and cross-process state correctness

**What V1 does**

- `monitor.py` keeps attempt counters in memory and writes alerts to `state.json` without locking.
- Flask writes `state.json` atomically with a process-local `RLock`.
- `monitor.py` uses `(now - first).seconds`.
- Username extraction uses a regex over the message and takes the last `Account Name` match.
- Only brute-force alerts are persisted; `4688` and `1102` are console-only.
- The CLI `scheduler.py` loop runs every 10 seconds, while the web scheduler honors 1/6/24-hour intervals.

**Gap**

- A monitor write can race with a Flask write, losing alerts or producing a transient invalid file.
- Restarting the monitor resets counters, so a slow brute-force attempt spanning a restart may be missed.
- The regex can select the wrong account in complex 4625 records.
- The CLI scheduler’s 10-second loop does not match the documented hourly intent.
- PowerShell/log-clear alerts are not visible in the dashboard.

#### L19 — Testing and validation gaps

**What V1 does**

- No `tests/` directory, no pytest configuration, no CI workflow, no `.github/` directory.
- Validation has been manual: snapshot creation, verification, tamper injection, route smoke tests.

**Gap**

- No regression protection for hashing, Merkle logic, verification, or the admin/empty-baseline fix.
- No measured false-positive/false-negative rates for the monitor.
- No performance benchmarks for collection, hashing, Merkle build, anchoring, or verification.
- No adversarial test suite beyond ad-hoc checks.

#### L20 — Documentation and code drift

**What V1 does**

- Documentation describes the intended design.
- Some statements are broader than the code: for example, alert persistence is described generally, but only brute-force alerts are written to `state.json`; the CLI scheduler is described as hourly, but its loop sleeps 10 seconds.

**Gap**

- Readers may assume guarantees that the code does not provide.
- Documentation should distinguish intended design from current behavior.

---

## 4. Proposed solutions

> **V2 proposals are NOT implemented.** Each item below is a recommendation. Priorities assume the current local/LAN prototype; a production deployment would raise several items to Critical.

### 4.1 L1 — Move toward continuous collection

| Field | Detail |
|---|---|
| **Problem** | Snapshots are periodic and windowed; tampering between snapshots is invisible. |
| **Why it matters** | The integrity gap grows with the collection interval; the most damaging changes can happen just before the next snapshot. |
| **Proposed solution** | Collect continuously via Windows Event Forwarding (WEF) or a local event subscription, buffer events, and anchor short checkpoints. |
| **How it works** | Endpoints forward Security/System/PowerShell events to a collector; the collector assigns a monotonic sequence, appends to a queue, and a checkpoint service periodically Merkle-izes batches and anchors them. |
| **Technologies** | WEF + WinRM, Windows Event Log API (`EvtSubscribe`), Fluent Bit/Vector, Kafka/Redis Streams, a collector service. |
| **Expected improvement** | Near-real-time coverage; much smaller tamper window; events are captured before local deletion. |
| **Trade-offs** | More infrastructure, storage, and operational complexity; requires domain/WEF configuration. |
| **Priority** | **High** (production), **Medium** (learning prototype; a shorter interval is a cheaper first step). |

### 4.2 L2 — Make limits explicit and names collision-safe

| Field | Detail |
|---|---|
| **Problem** | Fixed 1-hour window, 100-event cap, and second-resolution snapshot names. |
| **Why it matters** | Silent truncation undermines completeness; name collisions can overwrite local evidence. |
| **Proposed solution** | Configurable window/cap; pagination or explicit truncation metadata; unique snapshot IDs (UTC timestamp with milliseconds + UUID); atomic write with collision detection. |
| **How it works** | Query in record-ID pages, record `collected`, `truncated`, and `next_record_id` in metadata; name snapshots with a UUID; refuse to overwrite an existing file. |
| **Technologies** | `Get-WinEvent` with `RecordId` ranges, `uuid4`, `os.open(..., O_EXCL)`, config file/env vars. |
| **Expected improvement** | No silent loss; reproducible naming; safer concurrent creation. |
| **Trade-offs** | More metadata and code paths; pagination increases collection time. |
| **Priority** | **High**. |

### 4.3 L3 — Expand event and channel coverage

| Field | Detail |
|---|---|
| **Problem** | Only four Event IDs and only the Security channel are collected. |
| **Why it matters** | Many high-value events (credential use, service/task persistence, account changes, PowerShell) are outside the integrity baseline. |
| **Proposed solution** | Make event IDs/channels configurable; add a curated high-value set and document audit-policy prerequisites. |
| **How it works** | A config file lists channels and IDs; the collector iterates channels; a subscription (WEF) can forward events continuously. |
| **Technologies** | Security/System/PowerShell Operational logs, Sysmon (optional), WEF subscriptions, config-driven collector. |
| **Expected improvement** | Broader detection and integrity coverage; better forensic value. |
| **Trade-offs** | Higher volume, cost, and noise; requires audit policy and tuning. |
| **Priority** | **High** (production), **Medium** (prototype). |

### 4.4 L4 — Hash complete, canonical event records

| Field | Detail |
|---|---|
| **Problem** | Only five fields are hashed; `Message` and security-relevant fields are excluded. |
| **Why it matters** | Changes to command lines, target accounts, or failure reasons are currently invisible to integrity verification. |
| **Proposed solution** | Canonicalize and hash the complete event record (or a complete raw XML plus a normalized view), with an explicit schema/version. |
| **How it works** | Capture the raw event XML, parse it into a canonical JSON structure (sorted keys, normalized types, UTF-8), hash the canonical bytes, and store the raw record or an encrypted/compressed copy. |
| **Technologies** | Windows Event XML, JSON Canonicalization Scheme (RFC 8785), SHA-256, zstd/gzip, optional field-level redaction. |
| **Expected improvement** | Full-record integrity; changes to any covered field are detected. |
| **Trade-offs** | Larger snapshots, privacy/redaction requirements, schema stability across Windows versions. |
| **Priority** | **High**. |

### 4.5 L5 — Bind metadata and counts into the anchor

| Field | Detail |
|---|---|
| **Problem** | Metadata is not covered by the Merkle root; events without `record_id` are silently skipped; counts can disagree. |
| **Why it matters** | An attacker can alter timestamps or counts without detection, and silent omission weakens completeness. |
| **Proposed solution** | Anchor a signed/canonical manifest containing metadata, schema version, event count, window, previous root, and the Merkle root; fail closed on missing `record_id`. |
| **How it works** | Build `manifest = {version, snapshot_id, start, end, event_count, previous_root, merkle_root}`; hash the canonical manifest and store that hash on-chain (or store the Merkle root of a tree whose leaves include the manifest). |
| **Technologies** | Canonical JSON, SHA-256, optional ECDSA signature, on-chain `bytes32` manifest hash. |
| **Expected improvement** | Metadata tampering is detected; counts and window are verifiable; no silent drops. |
| **Trade-offs** | Contract/format changes; migration for existing snapshots. |
| **Priority** | **High**. |

### 4.6 L6 — Strengthen legacy-format handling

| Field | Detail |
|---|---|
| **Problem** | Legacy snapshots lack normalized payloads, so per-event localization is weaker. |
| **Why it matters** | Old anchors may be the only evidence for older activity. |
| **Proposed solution** | Migrate or re-snapshot legacy data; mark legacy entries as “root-only verification”; document the limitation. |
| **How it works** | During verification, report `verification_level: root_only` for entries without `normalized`; optionally create a new V2 snapshot with full records. |
| **Technologies** | Migration script, schema versioning, verification metadata. |
| **Expected improvement** | Clear, honest verification status; no false sense of per-event coverage. |
| **Trade-offs** | Legacy anchors cannot gain data that was never stored. |
| **Priority** | **Medium**. |

### 4.7 L7 — Move snapshots to independent, durable storage

| Field | Detail |
|---|---|
| **Problem** | Local JSON can be modified/deleted; there is no recovery, encryption, or backup. |
| **Why it matters** | The chain can detect loss but cannot restore evidence. |
| **Proposed solution** | Store snapshots in an append-only/WORM object store or remote server, replicate them, encrypt at rest, and restrict file permissions. |
| **How it works** | The collector writes to a remote object store with immutability/retention locks; the local machine keeps only a cache; verification reads from the protected store. |
| **Technologies** | S3 Object Lock, MinIO, Azure Blob immutable storage, a hardened SFTP/SSH server, filesystem ACLs, LUKS/BitLocker, backup jobs. |
| **Expected improvement** | Local compromise no longer destroys the evidence; recovery and retention improve. |
| **Trade-offs** | Infrastructure, credentials, cost, and availability dependencies. |
| **Priority** | **High** (production), **Medium** (prototype: at least encrypt and back up). |

### 4.8 L8 — Protect the trust anchor and UI state

| Field | Detail |
|---|---|
| **Problem** | `contract_address.txt` can be swapped; `state.json` can be forged or stale. |
| **Why it matters** | A swapped address can make tampered data verify against an attacker-controlled contract; a forged state can show “Verified”. |
| **Proposed solution** | Pin the contract address out-of-band (signed config, hardcoded allowlist, remote configuration), verify contract bytecode/owner, and compute UI integrity live from the chain. |
| **How it works** | Store the expected address + chain ID + bytecode hash in a signed config; on startup, compare the deployed bytecode hash; require an explicit trust-on-first-use confirmation; sign `state.json` or recompute status per request. |
| **Technologies** | ECDSA/Ed25519 signatures, config integrity checks, chain ID, contract bytecode hash, HMAC for local state. |
| **Expected improvement** | Prevents silent trust-anchor substitution; UI labels reflect live verification. |
| **Trade-offs** | Key/config management; migration of existing deployments. |
| **Priority** | **High**. |

### 4.9 L9 — Close the pre-collection gap

| Field | Detail |
|---|---|
| **Problem** | Tampering or deletion before collection is undetectable; the first baseline defines trust. |
| **Why it matters** | An attacker can clean up before the snapshot; the chain then faithfully anchors incomplete data. |
| **Proposed solution** | Forward events continuously to a remote collector that is independent of the monitored host; establish a documented trust boundary at deployment. |
| **How it works** | WEF/agent forwards events in near real time; the remote collector timestamps and stores them; local deletion cannot remove the remote copy; the first baseline is created at a known deployment time. |
| **Technologies** | WEF, WinRM, syslog/CEF forwarders, remote collector, NTP/trusted time. |
| **Expected improvement** | Pre-collection tampering is largely mitigated; the trust boundary becomes explicit. |
| **Trade-offs** | Requires infrastructure and domain configuration; the remote collector becomes a high-value target. |
| **Priority** | **High** (production), **Medium** (prototype). |

### 4.10 L10 — Add completeness and gap detection

| Field | Detail |
|---|---|
| **Problem** | No pagination, backfill, continuity check, or completeness proof. |
| **Why it matters** | “Integrity of collected data” is not the same as “completeness of collection”. |
| **Proposed solution** | Record-ID watermarking, expected ranges, pagination, backfill, and a signed completeness statement per window. |
| **How it works** | Track the last seen `RecordId`; query forward in pages; detect unexpected jumps; record `{first_id, last_id, count, gaps}` in the manifest; alert on gaps. |
| **Technologies** | `Get-WinEvent` `RecordId` filters, checkpoint store, gap detector, manifest signing. |
| **Expected improvement** | Missing events become visible; truncation is explicit. |
| **Trade-offs** | Record IDs can reset after log clearing; need channel-specific handling. |
| **Priority** | **High**. |

### 4.11 L11 — Standardize time handling

| Field | Detail |
|---|---|
| **Problem** | Local time and UTC event time are mixed; `.seconds` is used; scheduler times lack timezone. |
| **Why it matters** | Window boundaries, brute-force detection, and scheduling can be wrong across time zones/DST. |
| **Proposed solution** | Use timezone-aware UTC everywhere; store event time and collection time separately; use `total_seconds()`; store scheduler times as epoch/ISO-8601 with timezone. |
| **How it works** | Parse Windows timestamps to aware UTC; use `datetime.now(timezone.utc)`; serialize with `Z`; parse scheduler values with `datetime.fromisoformat`; test DST transitions. |
| **Technologies** | Python `datetime.timezone`, `zoneinfo`, ISO-8601, NTP. |
| **Expected improvement** | Correct windows and scheduling; fewer false positives/negatives. |
| **Trade-offs** | Migration of existing state/snapshot timestamps. |
| **Priority** | **Medium**. |

### 4.12 L12 — Replace the development trust model for production

| Field | Detail |
|---|---|
| **Problem** | Ganache is local and ephemeral; the owner account is unlocked; no key rotation or contract audit. |
| **Why it matters** | A local dev chain is not an independent trust anchor; owner-key compromise allows re-anchoring. |
| **Proposed solution** | For production, use a permissioned chain or a transparency log, with managed keys (HSM/KMS), multi-signature ownership, and an audited contract. For the prototype, document the trust assumptions clearly. |
| **How it works** | Deploy to a permissioned network (e.g., Hyperledger Besu/Quorum) or use an append-only transparency log; sign transactions with a KMS-held key; require multiple approvals for anchoring; verify contract bytecode. |
| **Technologies** | Besu/Quorum, Ethereum testnet/mainnet, Sigstore/Rekor or Trillian, AWS KMS/CloudHSM, Gnosis Safe-style multisig. |
| **Expected improvement** | Independent, durable anchoring; reduced single-key risk. |
| **Trade-offs** | Cost, latency, governance, and operational complexity. |
| **Priority** | **High** (production), **Low** (learning prototype, if documented). |

### 4.13 L13 — Harden the dependency and compiler supply chain

| Field | Detail |
|---|---|
| **Problem** | Solidity compiler is downloaded at runtime; dependencies are unpinned; verification recompiles. |
| **Why it matters** | Reproducibility and availability; a substituted compiler could change behavior. |
| **Proposed solution** | Pin and verify the compiler; precompile and store the ABI/bytecode artifact; use a lockfile with hashes; avoid recompilation during verification. |
| **How it works** | Build the contract in CI, store `abi.json` + `bytecode` + compiler version/hash; verification attaches using the stored ABI; `requirements.txt`/lockfile pins exact versions. |
| **Technologies** | `pip-tools`/Poetry/uv lockfiles, `solc` binaries with checksums, CI artifacts. |
| **Expected improvement** | Reproducible builds; faster verification; fewer network dependencies. |
| **Trade-offs** | Build pipeline maintenance; artifact storage. |
| **Priority** | **Medium**. |

### 4.14 L14 — Add authentication, authorization, and least privilege

| Field | Detail |
|---|---|
| **Problem** | No auth; dashboard binds all interfaces; monitor inherits app privileges. |
| **Why it matters** | Anyone on the LAN can read data and trigger state changes. |
| **Proposed solution** | Add authentication and role-based authorization; bind to localhost by default; run the monitor as a dedicated least-privilege service/account. |
| **How it works** | Use Flask-Login/OIDC; protect all routes/APIs; add roles (viewer/operator/admin); bind `127.0.0.1` unless explicitly configured; grant only “read Security log” rights to a service account. |
| **Technologies** | Flask-Login, Authlib/OIDC, reverse proxy with mTLS, Windows service account, group policy. |
| **Expected improvement** | Prevents unauthorized access and privilege abuse. |
| **Trade-offs** | User management, session security, and deployment complexity. |
| **Priority** | **High** (if exposed beyond localhost), **Medium** (strict local-only prototype). |

### 4.15 L15 — Fix the path traversal (immediate)

| Field | Detail |
|---|---|
| **Problem** | `snapshot_name` is concatenated into a filesystem path without validation; `..%5C..%5C` escapes `snapshots/`. |
| **Why it matters** | Unauthenticated arbitrary `.json` read on the host; confirmed in testing. |
| **Proposed solution** | Validate the name against an allowlist pattern, resolve the path, and enforce that it stays inside `SNAPSHOT_DIR`. |
| **How it works** | Accept only `^snapshot_[0-9T:_-]+$`; reject `/`, `\`, `..`, NUL; compute `target = (SNAPSHOT_DIR / f"{name}.json").resolve()`; require `SNAPSHOT_DIR.resolve() in target.parents`; return 404 otherwise. |
| **Technologies** | `pathlib.Path.resolve()`, `werkzeug.security.safe_join`, regex validation, unit tests. |
| **Expected improvement** | Eliminates the confirmed traversal; prevents future path-based bugs. |
| **Trade-offs** | Minimal; legacy snapshot names must match the pattern. |
| **Priority** | **High** (do this first). |

### 4.16 L16 — Add baseline web security controls

| Field | Detail |
|---|---|
| **Problem** | No CSRF, rate limiting, security headers, or TLS hardening; state-changing APIs are open. |
| **Why it matters** | Once authentication exists, CSRF and abuse become relevant; resource exhaustion is already possible. |
| **Proposed solution** | CSRF tokens, rate limits, security headers, HSTS, proper certificate management, and authorization on every state-changing endpoint. |
| **How it works** | Use Flask-WTF CSRF, Flask-Limiter, a reverse proxy (Caddy/Nginx) with HSTS/CSP, and method-specific authorization checks. |
| **Technologies** | Flask-WTF, Flask-Limiter, Caddy/Nginx, mkcert/ACME, security headers middleware. |
| **Expected improvement** | Reduces cross-site and abuse risk; improves transport security. |
| **Trade-offs** | Configuration and certificate lifecycle management. |
| **Priority** | **High** (if networked), **Medium** (local only). |

### 4.17 L17 — Reduce information disclosure and add observability

| Field | Detail |
|---|---|
| **Problem** | APIs expose absolute paths, command logs, and alerts; monitor output is discarded; no retention policy. |
| **Why it matters** | Leaks aid attackers; missing logs hinder incident response. |
| **Proposed solution** | Minimize/redact API fields, authenticate access, add structured logging/metrics, supervise the monitor, and define retention/rotation. |
| **How it works** | Remove `path` from API responses; redact secrets/paths; emit JSON logs; add `/healthz` and metrics; rotate snapshots to an archive. |
| **Technologies** | Python `logging`, Prometheus/Grafana, Loki/ELK, log rotation, retention jobs. |
| **Expected improvement** | Better privacy and operability; failures become visible. |
| **Trade-offs** | Additional infrastructure and storage. |
| **Priority** | **Medium**. |

### 4.18 L18 — Fix monitor, scheduler, and state correctness

| Field | Detail |
|---|---|
| **Problem** | In-memory counters, `.seconds`, regex heuristic, only brute-force persistence, 10-second CLI scheduler, cross-process state race. |
| **Why it matters** | Missed alerts, wrong windows, lost state, and inconsistent scheduling. |
| **Proposed solution** | Persist counters, use `total_seconds()`, parse SID/username robustly, persist all alert types, enforce the configured interval, and use cross-process locking/atomic writes. |
| **How it works** | Store monitor state in SQLite/Redis with a lock; use `datetime` arithmetic in UTC; parse structured event XML; supervise the monitor with a health check; have the CLI scheduler honor the interval. |
| **Technologies** | SQLite/Redis, file locks (`msvcrt`/`portalocker`), Windows service manager (NSSM/WinSW), structured event XML. |
| **Expected improvement** | Reliable alerts and scheduling; no lost updates. |
| **Trade-offs** | More state management and dependencies. |
| **Priority** | **Medium**. |

### 4.19 L19 — Build an automated test and measurement suite

| Field | Detail |
|---|---|
| **Problem** | No automated tests, CI, accuracy measurement, or benchmarks. |
| **Why it matters** | Regressions in hashing/Merkle/verification are silent and high-impact. |
| **Proposed solution** | Unit, integration, security, and performance tests, with CI and documented metrics. |
| **How it works** | Unit-test normalization/hashing/Merkle proofs; integration-test snapshot/verify/tamper; API tests including traversal/auth; synthetic brute-force datasets for FPR/FNR; benchmark collection, Merkle build, anchoring, verification. |
| **Technologies** | pytest, Hypothesis, Flask test client, GitHub Actions, `pytest-benchmark`, coverage. |
| **Expected improvement** | Regression safety; quantified accuracy and performance; evidence for interviews. |
| **Trade-offs** | Time to write and maintain; test data must be realistic. |
| **Priority** | **High**. |

### 4.20 L20 — Keep documentation and code aligned

| Field | Detail |
|---|---|
| **Problem** | Some documentation claims are broader than the implementation. |
| **Why it matters** | Misstated guarantees undermine trust and interview credibility. |
| **Proposed solution** | Document implemented vs proposed behavior; add a limitations section; update docs with each change. |
| **How it works** | Maintain this document as the source of truth; add a “known limitations” section to README; review docs in PRs. |
| **Technologies** | Markdown docs, changelog, PR checklist. |
| **Expected improvement** | Accurate expectations and easier onboarding. |
| **Trade-offs** | Documentation maintenance effort. |
| **Priority** | **Low**. |

### 4.21 Prototype vs production: what to actually adopt

| Recommendation | Learning prototype (V1.1) | Production-oriented (V2) |
|---|---|---|
| Fix path traversal (L15) | **Yes, immediately** | Yes |
| Add auth if exposed (L14) | **Yes, if LAN-exposed** | Yes, with RBAC/OIDC |
| Bind metadata into anchor (L5) | **Yes** | Yes |
| Hash complete records (L4) | **Yes** | Yes, with redaction |
| Unique snapshot IDs + limits (L2) | **Yes** | Yes |
| Pin contract address (L8) | **Yes** | Yes, with KMS/multisig |
| Continuous WEF/remote collector (L1, L9) | Optional | **Yes** |
| Remote WORM storage (L7) | Optional | **Yes** |
| External chain/transparency log (L12) | No | **Yes** |
| Automated tests/CI (L19) | **Yes** | Yes |
| Full observability (L17) | Basic | **Yes** |

The key architectural point: **do not add blockchain complexity to compensate for a weak collection pipeline.** Continuous, independent collection and complete-record integrity matter more than the choice of chain.

---

## 5. Current vs proposed architecture

### 5.1 AegisChain V1 — implemented architecture

```
┌────────────────────────────── Windows host (V1, IMPLEMENTED) ──────────────────────────────┐
│                                                                                              │
│  Windows Security Log                                                                        │
│  (4624, 4625, 4688, 1102)                                                                    │
│        │  PowerShell Get-WinEvent                                                            │
│        ▼                                                                                     │
│  event_collector.py ──► normalize.py ──► hashing_engine.py ──► merkle_tree.py               │
│        │                     │                  │                    │                        │
│        │                     │ 5 fields         │ SHA-256            │ Merkle root            │
│        ▼                     ▼                  ▼                    ▼                        │
│  snapshot_manager.py ──► snapshots/snapshot_*.json (events + hashes + metadata)              │
│        │                                                                                     │
│        └──► web3.py storeLog(name, root) ──► Ganache 127.0.0.1:7545 ──► LogIntegrity.sol     │
│                                                                                              │
│  monitor.py ──► frontend/json/state.json ──► Flask dashboard (0.0.0.0:5000, HTTPS)           │
│  verification_engine.py ◄── contract_address.txt ◄── snapshots/*.json                        │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Implemented properties**

- Single host, local filesystem, local Ganache.
- Periodic snapshots, one Merkle root per snapshot.
- Local JSON holds full normalized events and per-event hashes.
- On-chain: snapshot name + root + owner + counter + block timestamp.
- Flask UI with no authentication.
- Monitor as a subprocess; brute-force alerts persisted to `state.json`.

### 5.2 AegisChain V2 — proposed architecture (NOT YET IMPLEMENTED)

```
┌───────────────────────────── V2 PROPOSAL — NOT YET IMPLEMENTED ─────────────────────────────┐
│                                                                                              │
│  [Windows endpoints]                                                                         │
│   Security / System / PowerShell / Sysmon logs                                               │
│        │  WEF / WinRM / agent (continuous forwarding)                                        │
│        ▼                                                                                     │
│  [Remote Collector Service]  ──►  [Queue / Buffer]                                           │
│        │                              │                                                      │
│        │  record-ID watermark         │                                                      │
│        │  gap detection               ▼                                                      │
│        └────────────────────►  [Full-record Canonicalizer + SHA-256]                         │
│                                        │                                                     │
│                                        ▼                                                     │
│                                [Append-only Object Store / WORM]                             │
│                                (encrypted, replicated, retention-locked)                      │
│                                        │                                                     │
│                                        ▼                                                     │
│                                [Merkle Checkpoint Service]                                   │
│                                (manifest + metadata binding)                                 │
│                                        │                                                     │
│                                        ▼                                                     │
│                                [External Chain / Transparency Log]                           │
│                                (permissioned chain or Rekor/Trillian)                        │
│                                        │                                                     │
│                                        ▼                                                     │
│                                [Verification Service]                                        │
│                                        │                                                     │
│                                        ▼                                                     │
│                                [Authenticated Dashboard]                                     │
│                                (OIDC / RBAC / CSRF / HSTS)                                   │
│                                                                                              │
│  Cross-cutting (all NOT YET IMPLEMENTED):                                                    │
│   • Key management: KMS/HSM, multisig owner                                                  │
│   • Completeness proofs and gap alerts                                                       │
│   • Metrics, structured logs, health checks                                                  │
│   • Automated tests, CI, performance and accuracy measurement                                │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Labeling rule:** every bracketed V2 component above is **NOT YET IMPLEMENTED**. V1 remains the only implemented architecture.

### 5.3 Trust-boundary comparison

| Boundary | V1 (implemented) | V2 (proposed) |
|---|---|---|
| Collection | Local PowerShell on the monitored host | Remote collector fed by WEF/agent |
| Storage | Local JSON on the monitored host | Remote WORM/object store |
| Anchor | Local Ganache | Permissioned chain or transparency log |
| Keys | Unlocked Ganache account | KMS/HSM + multisig |
| Verification | Local script reading local files | Verification service reading protected storage |
| UI | Unauthenticated Flask on LAN | Authenticated dashboard with RBAC |
| Completeness | Not proven | Record-ID watermarks + gap detection |

---

## 6. Prioritized improvement roadmap

### Phase 1 — Essential integrity and immediate security fixes

| Order | Item | Why first | Dependencies |
|---|---|---|---|
| 1 | **L15 path traversal fix** | Confirmed unauthenticated vulnerability | None |
| 2 | **L14 auth if LAN-exposed** | Stops unauthorized access and state changes | None |
| 3 | **L5 metadata binding** | Closes metadata/count tampering and silent omission | Snapshot format change |
| 4 | **L4 full-record hashing** | Covers security-relevant fields | Canonicalization design |
| 5 | **L2 unique IDs + explicit limits** | Prevents overwrite and silent truncation | Snapshot format change |
| 6 | **L8 pin contract address + live UI status** | Prevents trust-anchor substitution and stale labels | Config/signing |
| 7 | **L19 core automated tests** | Protects the above changes | Test harness |

**Phase 1 outcome:** the prototype remains local but no longer has a trivial file-read vulnerability, no silent empty/metadata tampering, and a verifiable trust anchor. This is the minimum credible V1.1.

### Phase 2 — Remote collection and operational security

| Order | Item | Why next | Dependencies |
|---|---|---|---|
| 1 | **L1/L9 continuous WEF or agent collection** | Closes the pre-collection gap | Windows/domain configuration |
| 2 | **L7 remote append-only storage** | Independent copy survives local compromise | Collector + storage |
| 3 | **L10 completeness/gap detection** | Proves collection coverage | Record-ID watermarking |
| 4 | **L11 UTC/timezone standardization** | Correct windows and scheduling | Collector + scheduler |
| 5 | **L12 key management and chain choice** | Reduces owner-key and dev-chain risk | KMS/multisig, chain selection |
| 6 | **L18 monitor/scheduler correctness** | Reliable alerts and state | Persistent state store |

**Phase 2 outcome:** collection is independent of the monitored host, evidence is durable, and the trust model is explicit. This is the first architecture that meaningfully addresses pre-collection tampering.

### Phase 3 — Advanced reliability and production orientation

| Order | Item | Why last | Dependencies |
|---|---|---|---|
| 1 | **L13 supply-chain hardening** | Reproducible builds and verification | CI/artifact pipeline |
| 2 | **L17 observability and retention** | Operability and incident response | Logging/metrics stack |
| 3 | **L6 legacy migration** | Cleaner verification semantics | V2 snapshot format |
| 4 | **L19 accuracy/performance measurement** | Quantified evidence | Synthetic datasets |
| 5 | **L20 documentation alignment** | Long-term maintainability | All of the above |
| 6 | **Scale work** (incremental Merkle, batching, sharding) | Needed only at volume | Stable V2 core |

**Dependency summary**

```
Path traversal/auth
      │
      ▼
Metadata binding + full-record hashing + unique IDs
      │
      ▼
Contract-address pinning + tests
      │
      ▼
Continuous remote collection + remote storage + completeness
      │
      ▼
Key management + external chain/transparency log
      │
      ▼
Observability + accuracy/performance + scale
```

**Implementation-order rationale:** fix exploitable application issues first; then strengthen the integrity model; then move collection off the monitored host; only then change the chain/trust infrastructure. Adding a stronger chain before fixing collection would still anchor incomplete or tampered data.

---

## 7. Interview preparation

### Q1. Can an attacker modify Windows logs before a snapshot is created?

**Yes.** V1 collects periodically, so anything changed or deleted before collection is not represented in the snapshot. The blockchain anchors what was collected, not what existed. Mitigation: continuous forwarding to a remote collector and gap detection (V2, not implemented).

### Q2. Does blockchain make the original Windows logs immutable?

**No.** The original logs remain ordinary Windows logs and can be edited or cleared. The chain stores a Merkle root of a snapshot. It makes **tampering detectable relative to that anchor**, not the source logs immutable.

### Q3. What happens if someone deletes the JSON snapshot?

**The deletion is detectable, but the content is not recoverable from the chain.** Verification iterates on-chain anchors and reports `snapshot_file_missing_or_invalid` when the local file is absent. The chain holds only the root and name, not the events.

### Q4. Why is remote event collection useful?

Because it removes the collection point from the monitored host. If an attacker deletes local logs, the remote collector already has a copy. It also enables continuous collection, completeness checks, and independent storage.

### Q5. Why hash the complete event record?

Because security-relevant data lives outside the five normalized fields: command lines, target usernames, failure reasons, SIDs, logon types. Hashing only metadata means changes to those fields are invisible. Complete-record hashing (with canonicalization and optional redaction) closes that gap.

### Q6. What is the difference between integrity and completeness?

- **Integrity:** the data you have has not changed since it was anchored.
- **Completeness:** you have all the data you should have.

V1 provides integrity for collected snapshots but does not prove completeness. A chain can faithfully anchor an incomplete dataset. Completeness needs watermarks, record-ID continuity, gap detection, and independent collection.

### Q7. What happens if the blockchain owner's private key is compromised?

An attacker with the owner key can anchor arbitrary new roots. Existing anchors remain, but the attacker can add entries that make tampered data appear valid if verification trusts the same contract/owner. Mitigations: KMS/HSM, multisig, key rotation, contract-address pinning, and an independent trust anchor. V1 uses an unlocked Ganache account and has no key management.

### Q8. Why is Ganache not a production blockchain?

Ganache is a local, ephemeral development chain: single node, no real consensus or decentralization, unlocked accounts, and data loss on reset. It is excellent for learning and testing, but it is not an independent, durable, adversarial trust anchor.

### Q9. Why a Merkle tree instead of storing every hash on-chain?

One root commits to the whole batch, so on-chain storage is O(1) and cheap. A Merkle proof verifies one event in O(log n). Storing every hash on-chain would be expensive and reveal more metadata.

### Q10. Can an attacker edit the snapshot and recompute the Merkle root?

They can edit the local file and recompute a local root, but they cannot change the on-chain root without the owner key. Verification compares against the chain, so the recomputed root will not match. If they also control the owner key and the contract address, the trust model is broken.

### Q11. What if an attacker changes only the snapshot metadata (timestamps, event count)?

In V1, that is **not detected**, because the Merkle root covers event hashes, not metadata. V2 should anchor a manifest containing metadata, schema version, count, window, and previous root.

### Q12. What is the path traversal and why does it matter?

`/api/events/<snapshot_name>` concatenates the user-supplied name into a filesystem path. On Windows, `..%5C..%5Cfile` escapes `snapshots/` and reads arbitrary `.json` files. It is unauthenticated and was confirmed in testing. Fix: allowlist the name and enforce that the resolved path stays inside `SNAPSHOT_DIR`.

### Q13. Why is “no authentication” a problem for a local tool?

Because the app binds `0.0.0.0`, not `127.0.0.1`. Anyone on the same network can read events, alerts, and command logs, and can trigger refresh, redeploy, monitor start/stop, and scheduler changes. Local-only tools should bind to localhost or require authentication.

### Q14. Why is the contract address file a security concern?

`contract_address.txt` is the pointer verification trusts. If an attacker can edit it, they can point verification at a contract they control, re-anchor tampered data, and make verification pass. The address must be pinned and authenticated out-of-band.

### Q15. How do you detect which event was tampered?

Rebuild the Merkle tree from stored hashes, compare to the on-chain root, then re-hash each normalized event and compare to its stored hash. On mismatch, generate a Merkle proof and report the event ID, original hash, new hash, and proof validity.

### Q16. What are the false-positive risks in the monitor?

The brute-force rule is a fixed threshold (5 failures in 60 seconds). Legitimate failed logins, service accounts, or shared accounts can trigger it. The code ignores `SYSTEM`, `LOCAL SERVICE`, and `NETWORK SERVICE`, but there is no measured false-positive rate. A production system needs baselining, allowlists, and tuning.

### Q17. What would you fix first?

1. The confirmed path traversal. 2. Authentication if the app is network-exposed. 3. Metadata binding and full-record hashing. 4. Unique snapshot IDs and explicit truncation. 5. Contract-address pinning and automated tests.

### Q18. What is the most important architectural weakness?

The integrity guarantee is limited by the collection pipeline and the trust anchor. V1 proves “the data I collected has not changed since I anchored it.” It does not prove “I collected all relevant events” or “the anchor itself is genuine.” Remote continuous collection plus authenticated anchor pinning addresses that.

### Q19. Is this a decentralized system?

No. V1 uses a local Ganache node controlled by the same environment. It demonstrates blockchain anchoring mechanics, not decentralized trust. A production design would use a permissioned chain or transparency log with independent governance.

### Q20. What did you learn from the project?

Canonicalization and deterministic hashing, Merkle proofs, the difference between integrity and completeness, Windows event-log privilege requirements, fail-closed error handling, the gap between “documented” and “implemented”, and the importance of application security (auth, path validation, secret hygiene) around an integrity system.

---

## 8. Final assessment

### 8.1 What the existing project successfully demonstrates

- A complete, working pipeline from Windows event collection to on-chain anchoring.
- Deterministic normalization and SHA-256 hashing.
- Merkle tree construction, proof generation, and proof verification.
- End-to-end verification with per-event tamper localization.
- A clear separation between local evidence (snapshots) and the on-chain commitment (root).
- A functioning Flask dashboard, scheduler, and rule-based monitor.
- Honest fail-closed behavior for unreadable logs and empty baselines (after the fix).
- A documented, reproducible repository with a license and dependency manifest.

### 8.2 What it does not guarantee

- That every relevant event was collected.
- That events were not modified or deleted before collection.
- That snapshot metadata is authentic (metadata is outside the Merkle root).
- That the local snapshot store is durable or confidential.
- That the contract address and owner key are trustworthy.
- That the dashboard is access-controlled.
- Measured detection accuracy or performance.

### 8.3 Most important architectural weakness

**The system’s integrity guarantee is bounded by collection and trust-anchor authenticity.** V1 can faithfully prove that a collected dataset has not changed, while remaining blind to pre-collection tampering, collection gaps, metadata changes, and a swapped contract address. Strengthening the chain without fixing collection would still anchor an incomplete or untrusted dataset.

### 8.4 The three most valuable improvements

1. **Continuous, independent remote collection with completeness/gap detection** — closes the pre-collection gap and turns “integrity of what we have” into “integrity of what we should have.”
2. **Complete-record canonical hashing plus metadata/manifest binding** — protects security-relevant fields and makes timestamps, counts, and window verifiable.
3. **Trust-anchor and application hardening** — pin and authenticate the contract address, use managed keys/multisig, add authentication/RBAC, and fix the confirmed path traversal.

If only one change is possible before any demonstration: **fix the path traversal and bind metadata into the anchor.** Those are small, high-impact, and directly improve both security and the integrity story.

---

## Appendix A – Source-code evidence map

| Finding | Evidence |
|---|---|
| Event IDs limited to four | `backend/event_collector.py`: `TARGET_EVENT_IDS = [4624, 4625, 4688, 1102]` |
| 1-hour window | `backend/snapshot_manager.py`: `start_time = end_time - timedelta(hours=1)` |
| 100-event cap | `backend/snapshot_manager.py`: `collect_events(..., max_events=100)`; `event_collector` `-MaxEvents` |
| Five hashed fields | `backend/normalize.py`: `FIELDS_TO_KEEP` |
| Canonical JSON | `backend/normalize.py`: `sort_keys=True, separators=(",", ":")` |
| SHA-256 | `backend/hashing_engine.py` |
| Merkle pair hashing, odd duplication, empty root | `backend/merkle_tree.py`: `hash_pair`, `_build_merkle_levels`, `build_merkle_tree` |
| Snapshot format and metadata | `backend/snapshot_manager.py`: `save_snapshot` |
| Silent skip of missing `record_id` | `backend/snapshot_manager.py`: `if record_id is None: continue` |
| Second-resolution snapshot name | `backend/snapshot_manager.py`: `strftime("%Y-%m-%dT%H-%M-%S")` |
| Append-only, owner-only contract | `smart_contract/LogIntegrity.sol`: `onlyOwner`, `storeLog`, `getLog`, no update/delete |
| Unlocked Ganache account | `backend/blockchain_interface.py`: `web3.eth.accounts[0]`, `default_account` |
| Runtime solc install | `backend/blockchain_interface.py`: `install_solc("0.8.0")` |
| Verification root + per-event checks | `backend/verification_engine.py`: `verify_snapshot` |
| Metadata not verified | `backend/verification_engine.py`: only entries/root are checked |
| Legacy format handling | `backend/verification_engine.py`: `extract_entries` |
| Monitor thresholds | `backend/monitor.py`: `FAILED_LOGIN_THRESHOLD = 5`, `WINDOW_SECONDS = 60` |
| `.seconds` usage | `backend/monitor.py`: `(now - failed_attempts[key][0]).seconds` |
| Only brute-force alerts persisted | `backend/monitor.py`: `write_alert` called only from `handle_failed_login` |
| CLI scheduler 10-second loop | `backend/scheduler.py`: `time.sleep(10)` |
| Web scheduler intervals | `frontend/app.py`: `scheduler_tick`, `interval_hours in {1, 6, 24}`, `SCHEDULER_POLL_SECONDS = 10` |
| No authentication | `frontend/app.py`: no `login_required`/auth checks |
| Binds all interfaces | `frontend/app.py`: `app.run(host="0.0.0.0", port=5000, ...)` |
| Path traversal | `frontend/app.py`: `api_events` uses `SNAPSHOT_DIR / f"{snapshot_name}.json"` |
| API info exposure | `frontend/app.py`: `api_status` returns `command_logs`; `api_snapshots` returns rows with `path` |
| State atomic save | `frontend/app.py`: `save_state` uses temp file + `os.replace` |
| Cross-process state risk | `backend/monitor.py`: `write_alert` reads/writes `state.json` without a lock |
| Stale UI integrity labels | `frontend/app.py`: `latest_snapshot_rows` derives status from `state["status"]` |
| No tests/CI | Repository scan: no `tests/`, no `.github/`, no pytest config |
| Unpinned dependencies | `requirements.txt`: lower-bound versions only |

---

## Appendix B – Verification status and uncertain claims

| Claim | Status |
|---|---|
| Path traversal via `..%5C..%5C` | **Confirmed** with Flask test client (HTTP 200, arbitrary `.json` read) |
| Non-elevated Security-log read fails | **Confirmed** by direct probe (`Attempted to perform an unauthorized operation`) |
| Non-elevated snapshot refusal | **Confirmed** (exit code 2, no snapshot written) |
| Route smoke tests | **Confirmed** (all dashboard pages/APIs returned 200 with empty state) |
| Tamper detection | **Observed during development** (editing a snapshot caused verification to report a specific event ID); not a formal benchmark |
| Elevated vs non-elevated event counts | **Observed during development** (elevated captured 45–51 events; non-elevated 0 with access denied); not a benchmark |
| `4688` audit policy enabled | **Unverified** — environment-specific |
| Ganache binds only localhost | **Unverified** — default assumption, not checked in configuration |
| Browser trusts the mkcert CA | **Unverified** |
| `Get-WinEvent -MaxEvents` ordering | **Assumption** — Windows returns newest events first; not explicitly tested here |
| Snapshot name collision overwrite | **Code-level inference** — not reproduced |
| Cross-process `state.json` race | **Code-level inference** — not reproduced |
| Encoding behavior across locales | **Unverified** — no multi-locale test |
| Detection false-positive/negative rates | **Not measured** |
| Performance/throughput | **Not benchmarked** |
| Smart-contract security audit | **Not performed** |
| Field stability across Windows versions | **Unverified** |

---

## Appendix C – Validation performed

| Check | Method | Result |
|---|---|---|
| Python compilation | `python -m compileall backend frontend/app.py` | Passed |
| Route smoke tests | Flask test client, GET on all pages/APIs with empty state | All 200 |
| Empty-baseline refusal | Non-elevated `python main.py snapshot` | Exit 2; no snapshot written |
| Path traversal | Flask test client `GET /api/events/..%5C..%5Cprobe` | 200; leaked probe JSON |
| Tamper localization | Manual snapshot edit + `verify` | Reported specific event ID (development observation) |
| Repository hygiene | `git check-ignore`, tracked-file scan | No runtime/secrets tracked |

These are development checks, not a formal test suite, and they do not establish production assurance.

---

## Appendix D – Glossary

| Term | Meaning |
|---|---|
| **Anchor** | The on-chain value (Merkle root + snapshot name) used as the trusted reference |
| **Canonical JSON** | Deterministic JSON serialization (sorted keys, fixed separators) so hashing is stable |
| **Completeness** | Guarantee that all expected events were collected |
| **Integrity** | Guarantee that collected data has not changed since it was anchored |
| **Merkle root** | A single hash committing to a set of leaf hashes |
| **Merkle proof** | A logarithmic-size path proving a leaf belongs to a given root |
| **Tamper-evident** | Tampering can be detected, but not necessarily prevented |
| **Tamper-proof** | Tampering is prevented (not claimed by this project) |
| **Trust boundary** | The set of components and keys whose compromise breaks the guarantee |
| **WEF** | Windows Event Forwarding |
| **WORM** | Write Once Read Many storage with retention/immutability |
| **Transparency log** | An append-only, publicly verifiable log (e.g., Trillian, Rekor) |
| **RBAC** | Role-Based Access Control |
| **HSM/KMS** | Hardware Security Module / Key Management Service |
| **FPR/FNR** | False Positive Rate / False Negative Rate |

---

*End of document.*
