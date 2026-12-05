import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, url_for


FRONTEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = FRONTEND_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
SNAPSHOT_DIR = PROJECT_ROOT / "snapshots"
CONTRACT_ADDRESS_FILE = PROJECT_ROOT / "contract_address.txt"

HTML_DIR = FRONTEND_DIR / "html"
CSS_DIR = FRONTEND_DIR / "css"
JS_DIR = FRONTEND_DIR / "js"
JSON_DIR = FRONTEND_DIR / "json"
CERTS_DIR = FRONTEND_DIR / "certs"
CERT_FILE = CERTS_DIR / "localhost-cert.pem"
KEY_FILE = CERTS_DIR / "localhost-key.pem"
STATE_FILE = JSON_DIR / "state.json"

JSON_DIR.mkdir(parents=True, exist_ok=True)

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Import backend modules directly
from snapshot_manager import create_snapshot, save_snapshot
from verification_engine import verify_snapshot
from blockchain_interface import (
    connect_to_blockchain,
    compile_contract,
    deploy_contract,
    attach_to_contract,
    store_log_hash,
    get_log_hash,
)
from monitor import start_monitor as start_monitor_backend
from scheduler import start_scheduler

app = Flask(__name__, template_folder=str(HTML_DIR))

MONITOR_PROC = None
SCHEDULER_THREAD = None
STATE_LOCK = threading.RLock()
SCHEDULER_THREAD_LOCK = threading.Lock()
BASELINE_REFRESH_LOCK = threading.Lock()
SCHEDULER_POLL_SECONDS = 10

BLOCKCHAIN_ERROR_HINTS = [
    "ganache",
    "failed to connect",
    "connection refused",
    "max retries exceeded",
    "rpc",
    "httpconnectionpool",
    "web3",
    "could not connect",
    "provider",
]


def default_state():
    return {
        "status": "IDLE",
        "alerts": [],
        "monitor_running": False,
        "last_snapshot": None,
        "event_count": 0,
        "merkle_root": None,
        "recent_activity": [],
        "tampered_snapshots": [],
        "command_logs": {
            "verification": [],
            "snapshot": [],
            "baseline": [],
            "monitor": [],
        },
        "scheduler": {
            "enabled": False,
            "interval_hours": 24,
            "next_refresh": None,
            "last_refresh_mode": "manual",
            "last_refresh_at": None,
        },
        "updated_at": None,
    }


def normalize_activity_entry(entry):
    if isinstance(entry, dict):
        timestamp = entry.get("time") or entry.get("timestamp")
        message = entry.get("message")
        if message:
            return {"time": timestamp, "message": str(message)}
        return None

    if isinstance(entry, str):
        match = re.match(r"^\[([^\]]+)\]\s*(.*)$", entry.strip())
        if match:
            return {"time": match.group(1), "message": match.group(2)}
        if entry.strip():
            return {"time": None, "message": entry.strip()}

    return None


def normalize_log_entry(entry):
    if isinstance(entry, dict):
        output = entry.get("output")
        if output is None:
            return None
        return {
            "time": entry.get("time"),
            "summary": entry.get("summary") or "Command output",
            "output": str(output),
        }

    if isinstance(entry, str):
        return {"time": None, "summary": "Command output", "output": entry}

    return None


def ensure_state_shape(raw_state):
    state = default_state()

    if isinstance(raw_state, dict):
        for key in ("status", "alerts", "monitor_running", "last_snapshot", "event_count", "merkle_root", "updated_at"):
            if key in raw_state:
                state[key] = raw_state[key]

        if isinstance(raw_state.get("tampered_snapshots"), list):
            state["tampered_snapshots"] = [str(item) for item in raw_state["tampered_snapshots"]]

    if not isinstance(state.get("alerts"), list):
        state["alerts"] = []
    if not isinstance(state.get("monitor_running"), bool):
        state["monitor_running"] = False
    try:
        state["event_count"] = int(state.get("event_count", 0))
    except Exception:
        state["event_count"] = 0

    recent_activity = []
    for item in (raw_state.get("recent_activity", []) if isinstance(raw_state, dict) else []):
        normalized = normalize_activity_entry(item)
        if normalized:
            recent_activity.append(normalized)
    state["recent_activity"] = recent_activity[:30]

    log_state = raw_state.get("command_logs") if isinstance(raw_state, dict) else {}
    if not isinstance(log_state, dict):
        log_state = {}

    for channel in ("verification", "snapshot", "baseline", "monitor"):
        normalized_logs = []
        for item in log_state.get(channel, []) if isinstance(log_state.get(channel, []), list) else []:
            normalized = normalize_log_entry(item)
            if normalized:
                normalized_logs.append(normalized)
        state["command_logs"][channel] = normalized_logs[:20]

    scheduler_raw = raw_state.get("scheduler") if isinstance(raw_state, dict) else {}
    if not isinstance(scheduler_raw, dict):
        scheduler_raw = {}
    state["scheduler"]["enabled"] = bool(scheduler_raw.get("enabled", state["scheduler"]["enabled"]))
    interval = scheduler_raw.get("interval_hours", state["scheduler"]["interval_hours"])
    try:
        interval = int(interval)
    except Exception:
        interval = state["scheduler"]["interval_hours"]
    if interval not in {1, 6, 24}:
        interval = 24
    state["scheduler"]["interval_hours"] = interval
    state["scheduler"]["next_refresh"] = scheduler_raw.get("next_refresh")
    state["scheduler"]["last_refresh_mode"] = scheduler_raw.get("last_refresh_mode", "manual")
    state["scheduler"]["last_refresh_at"] = scheduler_raw.get("last_refresh_at")

    return state


def load_state():
    if not STATE_FILE.exists():
        return default_state()

    # Atomic saves prevent partial reads. Retry briefly in case an external
    # process (editor, backup agent) holds a transient lock on the file.
    with STATE_LOCK:
        for attempt in range(4):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return ensure_state_shape(data)
            except (OSError, json.JSONDecodeError):
                if attempt == 3:
                    return default_state()
                time.sleep(0.02)

    return default_state()


def save_state(state):
    state = ensure_state_shape(state if isinstance(state, dict) else {})
    payload = json.dumps(state, indent=2)

    with STATE_LOCK:
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=str(STATE_FILE.parent),
                prefix=".state-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = handle.name
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())

            for attempt in range(5):
                try:
                    os.replace(temp_path, STATE_FILE)
                    temp_path = None
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.03)
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass


def add_activity(state, message):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    state["recent_activity"].insert(0, {"time": stamp, "message": message})
    state["recent_activity"] = state["recent_activity"][:30]
    state["updated_at"] = stamp


def append_command_log(state, channel, summary, output_text):
    logs = state.get("command_logs", {})
    bucket = logs.get(channel)
    if not isinstance(bucket, list):
        return

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bucket.insert(
        0,
        {
            "time": stamp,
            "summary": summary,
            "output": (output_text or "").strip() or "(No command output)",
        },
    )
    logs[channel] = bucket[:20]


def is_blockchain_error(output_text):
    lowered = (output_text or "").lower()
    return any(hint in lowered for hint in BLOCKCHAIN_ERROR_HINTS)


def friendly_error_info(output_text, fallback_title="Operation failed", fallback_message="The command did not complete successfully."):
    technical = (output_text or "").strip() or "No technical details captured."
    lowered = technical.lower()

    if (
        "security event log" in lowered
        or "run this process as administrator" in lowered
        or "unauthorized operation" in lowered
    ):
        return {
            "title": "Administrator rights required",
            "message": (
                "Windows only lets elevated processes read the Security event "
                "log. No baseline was created, because storing an empty "
                "baseline would produce a meaningless integrity record. Start "
                "the app from a terminal opened with 'Run as Administrator'."
            ),
            "causes": [
                "The Flask server was started without 'Run as Administrator'",
                "The terminal running the app is not elevated",
                "The app runs under a non-administrator service account",
            ],
            "technical": technical,
            "kind": "warning",
        }

    if "empty baseline" in lowered:
        return {
            "title": "No events to baseline",
            "message": (
                "The last hour contains no matching Security events, so no "
                "baseline was created. Generate log activity and retry."
            ),
            "causes": [
                "No 4624/4625/4688/1102 events in the last hour",
                "The collection window is empty",
            ],
            "technical": technical,
            "kind": "warning",
        }

    if is_blockchain_error(output_text):
        return {
            "title": "Blockchain connection unavailable",
            "message": "The system could not connect to the blockchain node. Integrity verification will continue using local snapshot data when possible.",
            "causes": [
                "Blockchain node is not running",
                "Ganache RPC port is not reachable",
                "Local network or RPC URL configuration issue",
            ],
            "technical": technical,
            "kind": "warning",
        }

    return {
        "title": fallback_title,
        "message": fallback_message,
        "causes": [
            "Unexpected runtime exception",
            "Dependency or environment mismatch",
            "Invalid command/runtime state",
        ],
        "technical": technical,
        "kind": "error",
    }


def short_hash(value, head=12, tail=7):
    if value is None:
        return "N/A"
    text = str(value)
    if text == "N/A":
        return text
    if len(text) <= head + tail + 3:
        return text
    return f"{text[:head]}...{text[-tail:]}"


def verification_meta(status):
    """Map a persisted verification status to presentation metadata."""

    normalized = str(status or "IDLE").upper()
    catalogue = {
        "SECURE": {
            "tone": "success",
            "label": "Integrity verified",
            "short": "Verified",
            "icon": "shield-check",
            "description": "All anchored snapshots match their blockchain records.",
        },
        "TAMPERED": {
            "tone": "danger",
            "label": "Integrity violation",
            "short": "Violation",
            "icon": "alert-triangle",
            "description": "One or more snapshots no longer match their anchors.",
        },
        "BLOCKCHAIN_UNAVAILABLE": {
            "tone": "warning",
            "label": "Anchor unavailable",
            "short": "Local only",
            "icon": "server",
            "description": "The blockchain node is unreachable; local data only.",
        },
        "ERROR": {
            "tone": "danger",
            "label": "Verification error",
            "short": "Error",
            "icon": "x",
            "description": "The last verification run did not complete.",
        },
    }

    return catalogue.get(
        normalized,
        {
            "tone": "neutral",
            "label": "Awaiting verification",
            "short": "Not run",
            "icon": "shield",
            "description": "Run a verification to compare logs with trusted anchors.",
        },
    )


def snapshot_status_meta(label):
    """Presentation metadata for a snapshot integrity label."""

    catalogue = {
        "Verified": {"tone": "success", "icon": "check"},
        "Violation": {"tone": "danger", "icon": "alert-triangle"},
        "Local Only": {"tone": "warning", "icon": "server"},
        "Not Checked": {"tone": "neutral", "icon": "clock"},
    }
    return catalogue.get(str(label or ""), {"tone": "neutral", "icon": "clock"})


def activity_meta(message):
    """Infer an icon, category and tone for an activity message.

    This only classifies existing activity text; it never fabricates events.
    """

    text = str(message or "").lower()

    if "monitor" in text:
        category, icon = "Monitoring", "activity"
    elif "verif" in text or "tamper" in text or "integrity" in text:
        category, icon = "Verification", "shield-check"
    elif any(token in text for token in ("baseline", "snapshot", "merkle", "blockchain", "anchor")):
        category, icon = "Baseline", "database"
    elif any(token in text for token in ("schedul", "automatic", "refresh")):
        category, icon = "Scheduler", "clock"
    else:
        category, icon = "System", "activity"

    if any(token in text for token in ("fail", "error", "tamper", "violation", "detected")):
        tone, icon = "danger", "alert-triangle"
    elif any(token in text for token in ("unavailable", "warning", "could not", "retry")):
        tone = "warning"
        icon = "alert-triangle" if "warning" in text else icon
    elif any(token in text for token in ("passed", "secure", "created", "recorded", "refreshed", "started", "enabled", "success")):
        tone = "success"
    elif any(token in text for token in ("stopped", "disabled")):
        tone = "neutral"
        icon = "power"
    else:
        tone = "info"

    return {"tone": tone, "icon": icon, "category": category}


def command_log_meta(channel, entry):
    """Presentation metadata for command audit entries."""

    output = str((entry or {}).get("output", "")).lower()
    summary = str((entry or {}).get("summary", "")).lower()

    if any(token in output for token in ("traceback", "exception", "failed", "error")):
        tone = "danger"
    elif any(token in output for token in ("secure", "success", "connected", "deployed", "stored on blockchain")):
        tone = "success"
    elif any(token in output for token in ("warning", "unavailable", "not running")):
        tone = "warning"
    else:
        tone = "info"

    icons = {
        "verification": "shield-check",
        "snapshot": "database",
        "baseline": "layers",
        "monitor": "activity",
    }

    return {
        "tone": tone,
        "icon": icons.get(channel, "terminal"),
        "category": channel.capitalize(),
    }


def read_contract_address():
    if not CONTRACT_ADDRESS_FILE.exists():
        return None
    try:
        value = CONTRACT_ADDRESS_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return None
    return value or None


def compute_next_refresh(interval_hours, reference=None):
    base = reference or datetime.now()
    return (base + timedelta(hours=interval_hours)).strftime("%Y-%m-%d %I:%M %p")


def parse_refresh_time(value):
    if value is None:
        return None

    text = str(value).strip()
    if not text:
        return None

    for fmt in ("%Y-%m-%d %I:%M %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue

    return None


def resolve_ssl_context():
    if CERT_FILE.exists() and KEY_FILE.exists():
        return (str(CERT_FILE), str(KEY_FILE))
    return "adhoc"


def run_backend(mode):
    """Deprecated - kept for compatibility. Use direct backend function calls instead."""
    return subprocess.run(
        [sys.executable, "main.py", mode],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
    )


def run_setup():
    """Run contract setup directly."""
    web3 = connect_to_blockchain()
    abi, bytecode = compile_contract()
    print("Connected to blockchain")
    print("Compiling contract...")
    contract, address = deploy_contract(web3, abi, bytecode)
    with open(CONTRACT_ADDRESS_FILE, "w") as f:
        f.write(address)
    print("Contract deployed successfully")
    print("Contract address:", address)
    return {"web3": web3, "contract": contract, "address": address}


def load_contract():
    """Load contract from deployed address."""
    if not CONTRACT_ADDRESS_FILE.exists():
        raise Exception("Contract not deployed. Run setup first.")
    
    web3 = connect_to_blockchain()
    abi, _ = compile_contract()
    
    with open(CONTRACT_ADDRESS_FILE, "r") as f:
        address = f.read().strip()
    
    contract = attach_to_contract(web3, abi, address)
    return web3, contract


def run_snapshot():
    """Run snapshot creation directly and return snapshot info."""
    if not contract_configured():
        run_setup()
    
    web3, contract = load_contract()
    print("\nCreating snapshot...\n")
    snap_info = create_snapshot(web3, contract)
    
    # Update state with new snapshot info
    state = load_state()
    state["merkle_root"] = snap_info["merkle_root"]
    state["event_count"] = snap_info["event_count"]
    state["last_snapshot"] = snap_info["snapshot_name"]
    add_activity(state, "Snapshot created")
    if snap_info.get("merkle_root"):
        add_activity(state, f"Merkle root generated ({short_hash(snap_info['merkle_root'])})")
    add_activity(state, "Blockchain anchor recorded")
    save_state(state)
    
    return {"success": True, "snapshot_info": snap_info}


def parse_verify_output(output_text):
    blockchain_issue = is_blockchain_error(output_text)

    if "All snapshots are secure." in output_text:
        return {
            "status": "SECURE",
            "tampered_events": [],
            "tampered_snapshots": [],
            "blockchain_issue": blockchain_issue,
        }

    if "Tampering detected!" in output_text:
        tampered_ids = []
        tampered_snapshots = []

        block_matches = re.findall(
            r"Snapshot:\s*(.+?)\r?\nTampered Events:\s*(\[[^\n]*\])",
            output_text,
        )
        for snapshot_name, block in block_matches:
            clean_name = snapshot_name.strip()
            if clean_name:
                tampered_snapshots.append(clean_name)
            matches = [block]
            for block_item in matches:
                try:
                    parsed = ast.literal_eval(block_item)
                except Exception:
                    continue
                if not isinstance(parsed, list):
                    continue
                for item in parsed:
                    if isinstance(item, int):
                        tampered_ids.append(item)
                    elif isinstance(item, str) and item.isdigit():
                        tampered_ids.append(int(item))
                    elif isinstance(item, dict):
                        event_id = item.get("event_id")
                        if event_id is not None:
                            try:
                                tampered_ids.append(int(event_id))
                            except Exception:
                                tampered_ids.append(str(event_id))

        matches = re.findall(r"Tampered Events:\s*(\[[^\n]*\])", output_text)
        for block in matches:
            try:
                parsed = ast.literal_eval(block)
            except Exception:
                continue
            if not isinstance(parsed, list):
                continue
            for item in parsed:
                if isinstance(item, int):
                    tampered_ids.append(item)
                elif isinstance(item, str) and item.isdigit():
                    tampered_ids.append(int(item))
                elif isinstance(item, dict):
                    event_id = item.get("event_id")
                    if event_id is not None:
                        try:
                            tampered_ids.append(int(event_id))
                        except Exception:
                            tampered_ids.append(str(event_id))
        return {
            "status": "TAMPERED",
            "tampered_events": list(dict.fromkeys(tampered_ids)),
            "tampered_snapshots": list(dict.fromkeys(tampered_snapshots)),
            "blockchain_issue": blockchain_issue,
        }

    if blockchain_issue:
        return {
            "status": "BLOCKCHAIN_UNAVAILABLE",
            "tampered_events": [],
            "tampered_snapshots": [],
            "blockchain_issue": True,
        }

    return {
        "status": "ERROR",
        "tampered_events": [],
        "tampered_snapshots": [],
        "blockchain_issue": False,
    }


def parse_snapshot_output(output_text):
    root_match = re.search(r"Merkle root:\s*([0-9a-fA-F]+)", output_text)
    count_match = re.search(r"Events processed:\s*(\d+)", output_text)

    return {
        "success": "Snapshot stored on blockchain" in output_text,
        "merkle_root": root_match.group(1) if root_match else None,
        "event_count": int(count_match.group(1)) if count_match else 0,
        "blockchain_issue": is_blockchain_error(output_text),
    }


def parse_setup_output(output_text):
    address_match = re.search(r"Contract address:\s*([0-9a-zA-Zx]+)", output_text)
    return {"contract_address": address_match.group(1) if address_match else None}


def contract_configured():
    if not CONTRACT_ADDRESS_FILE.exists():
        return False
    try:
        return bool(CONTRACT_ADDRESS_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return False


def latest_snapshot_rows(limit=20, state=None):
    if not SNAPSHOT_DIR.exists():
        return []

    state = ensure_state_shape(state if isinstance(state, dict) else default_state())
    verify_status = state.get("status", "IDLE")
    tampered_snapshot_set = set(state.get("tampered_snapshots", []))

    rows = []
    files = sorted(
        SNAPSHOT_DIR.glob("snapshot_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    for path in files[:limit]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue

        metadata = data.get("metadata", {}) if isinstance(data, dict) else {}
        events = data.get("events", {}) if isinstance(data, dict) else {}
        hashes = data.get("hashes", {}) if isinstance(data, dict) else {}

        if isinstance(events, dict) and events:
            count = metadata.get("event_count", len(events))
        elif isinstance(hashes, dict) and hashes:
            count = metadata.get("event_count", len(hashes))
        elif isinstance(data, dict):
            legacy = {
                k: v for k, v in data.items() if k not in {"metadata", "events", "hashes"}
            }
            count = metadata.get("event_count", len(legacy))
        else:
            count = 0

        rows.append(
            {
                "snapshot_name": path.stem,
                "timestamp": metadata.get("end_time")
                or metadata.get("timestamp")
                or datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "event_count": count,
                "merkle_root": metadata.get("merkle_root", "N/A"),
                "merkle_root_short": short_hash(metadata.get("merkle_root", "N/A")),
                "integrity_status": (
                    "Verified"
                    if verify_status == "SECURE"
                    else "Violation"
                    if verify_status == "TAMPERED" and path.stem in tampered_snapshot_set
                    else "Verified"
                    if verify_status == "TAMPERED" and tampered_snapshot_set and path.stem not in tampered_snapshot_set
                    else "Violation"
                    if verify_status == "TAMPERED" and not tampered_snapshot_set
                    else "Local Only"
                    if verify_status == "BLOCKCHAIN_UNAVAILABLE"
                    else "Not Checked"
                ),
                "path": str(path),
            }
        )

    return rows


def _value_get(container, key, default=None):
    if isinstance(container, dict):
        return container.get(key, default)
    return getattr(container, key, default)


def _to_tx_hash(value):
    if value is None:
        return "Unavailable"

    if isinstance(value, str):
        return value

    if hasattr(value, "hex"):
        tx = value.hex()
    else:
        tx = str(value)

    if tx and not tx.startswith("0x") and all(ch in "0123456789abcdefABCDEF" for ch in tx):
        tx = f"0x{tx}"

    return tx or "Unavailable"


def _event_score(event_obj, latest_id, snapshot_name):
    args = _value_get(event_obj, "args", {}) or {}
    event_id = _value_get(args, "id")
    file_name = _value_get(args, "fileName")

    score = 0

    try:
        if event_id is not None and int(event_id) == int(latest_id):
            score += 2
    except Exception:
        pass

    if file_name is not None and str(file_name) == str(snapshot_name):
        score += 1

    return score


def _find_anchor_event(contract, latest_id, snapshot_name):
    events = []
    event_reader = contract.events.LogStored()

    lookup_attempts = [
        lambda: event_reader.get_logs(
            from_block=0,
            to_block="latest",
            argument_filters={"id": latest_id},
        ),
        lambda: event_reader.get_logs(
            fromBlock=0,
            toBlock="latest",
            argument_filters={"id": latest_id},
        ),
        lambda: contract.events.LogStored.get_logs(
            from_block=0,
            to_block="latest",
            argument_filters={"id": latest_id},
        ),
        lambda: contract.events.LogStored.create_filter(
            fromBlock=0,
            toBlock="latest",
            argument_filters={"id": latest_id},
        ).get_all_entries(),
        lambda: contract.events.LogStored.createFilter(
            fromBlock=0,
            toBlock="latest",
            argument_filters={"id": latest_id},
        ).get_all_entries(),
    ]

    for attempt in lookup_attempts:
        try:
            result = attempt() or []
            if isinstance(result, list):
                events = result
                if events:
                    break
        except Exception:
            continue

    if not events:
        return None

    ranked = sorted(
        events,
        key=lambda e: (
            _event_score(e, latest_id, snapshot_name),
            int(_value_get(e, "blockNumber", -1) or -1),
            int(_value_get(e, "logIndex", -1) or -1),
        ),
        reverse=True,
    )

    return ranked[0] if ranked else None


def latest_anchor():
    try:
        from blockchain_interface import (
            attach_to_contract,
            compile_contract,
            connect_to_blockchain,
            get_log_hash,
        )
    except Exception:
        return {"available": False, "reason": "unreachable", "technical": "Blockchain interface import failed"}

    if not contract_configured():
        return {"available": False, "reason": "not_configured"}

    try:
        address = CONTRACT_ADDRESS_FILE.read_text(encoding="utf-8").strip()
        web3 = connect_to_blockchain()
        abi, _ = compile_contract()
        contract = attach_to_contract(web3, abi, address)
        latest_id = contract.functions.logCounter().call()
        if latest_id == 0:
            return {"available": False, "reason": "no_anchor"}
        snapshot_name, root_bytes = get_log_hash(contract, latest_id)

        tx_hash = "Unavailable"
        block_number = "Unavailable"

        event_obj = _find_anchor_event(contract, latest_id, snapshot_name)
        if event_obj is not None:
            tx_hash = _to_tx_hash(_value_get(event_obj, "transactionHash"))
            block_number = _value_get(event_obj, "blockNumber", "Unavailable")

        return {
            "available": True,
            "snapshot_name": snapshot_name,
            "merkle_root": root_bytes.hex() if hasattr(root_bytes, "hex") else str(root_bytes),
            "transaction_hash": tx_hash,
            "block_number": block_number if block_number is not None else "Unavailable",
        }
    except Exception as exc:
        return {
            "available": False,
            "reason": "unreachable",
            "technical": str(exc),
        }


def baseline_create():
    """Create baseline directly using backend functions."""
    output_setup = ""
    output_snapshot = ""
    
    try:
        if not contract_configured():
            result = run_setup()
            output_setup = f"Connected to blockchain\nCompiling contract...\nContract deployed successfully\nContract address: {result['address']}"
        else:
            output_setup = "Contract already configured"
            result = {"address": None}
        
        # Run snapshot
        snap_result = run_snapshot()
        snap_info = snap_result.get("snapshot_info", {})
        output_snapshot = f"\nCreating snapshot...\n\nSnapshot stored on blockchain\nMerkle root: {snap_info.get('merkle_root')}\nEvents processed: {snap_info.get('event_count')}"
        
        return {
            "ok": True,
            "setup": type('obj', (object,), {'stdout': output_setup, 'stderr': '', 'returncode': 0})(),
            "setup_info": {"contract_address": result.get('address')},
            "snapshot": type('obj', (object,), {'stdout': output_snapshot, 'stderr': '', 'returncode': 0})(),
            "snapshot_info": {
                "merkle_root": snap_info.get("merkle_root"),
                "event_count": snap_info.get("event_count"),
                "success": True
            },
        }
    except Exception as e:
        output_snapshot = f"\nCreating snapshot...\n\nError: {str(e)}"
        return {
            "ok": False,
            "setup": type('obj', (object,), {'stdout': output_setup, 'stderr': str(e), 'returncode': 1})(),
            "setup_info": {},
            "snapshot": type('obj', (object,), {'stdout': output_snapshot, 'stderr': str(e), 'returncode': 1})(),
            "snapshot_info": {"success": False},
        }


def baseline_refresh():
    """Refresh baseline directly using backend functions."""
    output_setup = ""
    output_snapshot = ""
    
    try:
        # Always run setup (redeploy contract)
        result = run_setup()
        output_setup = f"Connected to blockchain\nCompiling contract...\nContract deployed successfully\nContract address: {result['address']}"
        
        # Run snapshot
        snap_result = run_snapshot()
        snap_info = snap_result.get("snapshot_info", {})
        output_snapshot = f"\nCreating snapshot...\n\nSnapshot stored on blockchain\nMerkle root: {snap_info.get('merkle_root')}\nEvents processed: {snap_info.get('event_count')}"
        
        return {
            "ok": True,
            "setup": type('obj', (object,), {'stdout': output_setup, 'stderr': '', 'returncode': 0})(),
            "setup_info": {"contract_address": result['address']},
            "snapshot": type('obj', (object,), {'stdout': output_snapshot, 'stderr': '', 'returncode': 0})(),
            "snapshot_info": {
                "merkle_root": snap_info.get("merkle_root"),
                "event_count": snap_info.get("event_count"),
                "success": True
            },
        }
    except Exception as e:
        output_snapshot = f"\nCreating snapshot...\n\nError: {str(e)}"
        return {
            "ok": False,
            "setup": type('obj', (object,), {'stdout': output_setup, 'stderr': str(e), 'returncode': 1})(),
            "setup_info": {},
            "snapshot": type('obj', (object,), {'stdout': output_snapshot, 'stderr': str(e), 'returncode': 1})(),
            "snapshot_info": {"success": False},
        }


def execute_baseline_refresh(refresh_source="manual", reschedule_on_failure=False):
    if not BASELINE_REFRESH_LOCK.acquire(blocking=False):
        return {
            "success": False,
            "status_code": 409,
            "message": "Baseline refresh already in progress",
            "output_setup": "",
            "output_snapshot": "",
            "output": "",
            "friendly_error": None,
        }

    try:
        state = load_state()
        result = baseline_refresh()

        output_setup = ""
        output_snapshot = ""
        if result["setup"] is not None:
            output_setup = (result["setup"].stdout or "") + ("\n" + result["setup"].stderr if result["setup"].stderr else "")
            append_command_log(state, "baseline", f"Baseline refresh setup ({refresh_source})", output_setup)
        if result["snapshot"] is not None:
            output_snapshot = (result["snapshot"].stdout or "") + ("\n" + result["snapshot"].stderr if result["snapshot"].stderr else "")
            append_command_log(state, "snapshot", f"Snapshot refresh ({refresh_source})", output_snapshot)

        output_combined = output_setup + ("\n" + output_snapshot if output_setup and output_snapshot else output_snapshot)

        if result["ok"]:
            info = result.get("snapshot_info", {})
            state["merkle_root"] = info.get("merkle_root")
            state["event_count"] = info.get("event_count", 0)
            snapshots = latest_snapshot_rows(1, state=state)
            state["last_snapshot"] = snapshots[0]["snapshot_name"] if snapshots else None
            state["scheduler"]["last_refresh_mode"] = refresh_source
            state["scheduler"]["last_refresh_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if state["scheduler"]["enabled"]:
                state["scheduler"]["next_refresh"] = compute_next_refresh(
                    state["scheduler"]["interval_hours"]
                )

            add_activity(state, "Snapshot created")
            if info.get("merkle_root"):
                add_activity(state, f"Merkle root generated ({short_hash(info['merkle_root'])})")
            add_activity(state, "Blockchain anchor recorded")
            add_activity(state, "Trusted baseline refreshed")
            save_state(state)
            return {
                "success": True,
                "status_code": 200,
                "message": "Baseline refreshed successfully",
                "output_setup": output_setup,
                "output_snapshot": output_snapshot,
                "output": output_combined,
                "friendly_error": None,
            }

        add_activity(state, "Baseline refresh failed")
        friendly = friendly_error_info(
            output_combined,
            fallback_title="Baseline refresh failed",
            fallback_message="Baseline refresh setup/snapshot commands failed.",
        )
        if reschedule_on_failure and state["scheduler"]["enabled"]:
            state["scheduler"]["next_refresh"] = compute_next_refresh(state["scheduler"]["interval_hours"])
            add_activity(state, "Automatic baseline refresh failed. Next retry scheduled.")
        save_state(state)
        return {
            "success": False,
            "status_code": 500,
            "message": "Failed to refresh baseline",
            "output_setup": output_setup,
            "output_snapshot": output_snapshot,
            "output": output_combined,
            "friendly_error": friendly,
        }
    finally:
        BASELINE_REFRESH_LOCK.release()


def scheduler_tick():
    state = load_state()
    scheduler_state = state.get("scheduler", {})
    if not scheduler_state.get("enabled", False):
        return

    interval_hours = scheduler_state.get("interval_hours", 24)
    try:
        interval_hours = int(interval_hours)
    except Exception:
        interval_hours = 24
    if interval_hours not in {1, 6, 24}:
        interval_hours = 24

    due_at = parse_refresh_time(scheduler_state.get("next_refresh"))
    if due_at is None:
        state["scheduler"]["next_refresh"] = compute_next_refresh(interval_hours)
        save_state(state)
        return

    if datetime.now() < due_at:
        return

    execute_baseline_refresh(refresh_source="automatic", reschedule_on_failure=True)


def scheduler_worker_loop():
    while True:
        try:
            scheduler_tick()
        except Exception as exc:
            state = load_state()
            add_activity(state, "Scheduler worker encountered an error")
            append_command_log(state, "baseline", "Scheduler worker error", str(exc))
            save_state(state)
        time.sleep(SCHEDULER_POLL_SECONDS)


def ensure_scheduler_worker_started():
    global SCHEDULER_THREAD
    if app.testing:
        return

    with SCHEDULER_THREAD_LOCK:
        if SCHEDULER_THREAD is not None and SCHEDULER_THREAD.is_alive():
            return
        SCHEDULER_THREAD = threading.Thread(
            target=scheduler_worker_loop,
            name="baseline-scheduler-worker",
            daemon=True,
        )
        SCHEDULER_THREAD.start()


def current_monitor_running():
    global MONITOR_PROC
    return MONITOR_PROC is not None and MONITOR_PROC.poll() is None


def verification_banner(parsed_status, tampered_events):
    if parsed_status == "SECURE":
        return {
            "kind": "success",
            "title": "System Integrity Verified",
            "message": "All monitored logs match the trusted blockchain snapshot.",
        }

    if parsed_status == "TAMPERED":
        return {
            "kind": "danger",
            "title": "Integrity Violation Detected",
            "message": "One or more log records were modified after snapshot creation.",
            "events": tampered_events,
        }

    if parsed_status == "BLOCKCHAIN_UNAVAILABLE":
        return {
            "kind": "warning",
            "title": "Blockchain Anchor Unavailable",
            "message": "Verification completed using local snapshot data only.",
        }

    return {
        "kind": "warning",
        "title": "Verification could not complete",
        "message": "The command ended with an unexpected error state.",
    }


@app.before_request
def ensure_background_workers():
    ensure_scheduler_worker_started()


@app.context_processor
def inject_presentation_helpers():
    return {
        "verification_meta": verification_meta,
        "snapshot_status_meta": snapshot_status_meta,
        "activity_meta": activity_meta,
        "command_log_meta": command_log_meta,
        "contract_address": read_contract_address(),
        "snapshot_dir_label": "snapshots/",
    }


@app.route("/css/<path:filename>")
def serve_css(filename):
    return send_from_directory(str(CSS_DIR), filename)


@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory(str(JS_DIR), filename)


@app.route("/")
def dashboard():
    state = load_state()
    monitor_running = current_monitor_running()
    if bool(state.get("monitor_running")) != monitor_running:
        state["monitor_running"] = monitor_running
        save_state(state)

    snapshots = latest_snapshot_rows(state=state)
    latest = snapshots[0] if snapshots else None

    return render_template(
        "dashboard.html",
        state=state,
        latest_snapshot=latest,
        snapshots=snapshots,
    )


@app.route("/verify", methods=["GET", "POST"])
def verify():
    state = load_state()
    result = None
    tampered_events = []
    output = ""
    banner = None
    friendly_error = None

    if request.method == "POST":
        try:
            status, result_data = verify_snapshot()
            
            # Build output similar to what subprocess would produce
            if status == "secure":
                output = "Running verification...\n\nAll snapshots are secure."
                result = "secure"
                add_activity(state, "Verification passed: all logs secure")
            elif status == "tampered":
                output = "Running verification...\n\nTampering detected!\n"
                for entry in result_data:
                    output += f"\nSnapshot: {entry['snapshot']}\nTampered Events: {entry['tampered_events']}\n"
                result = "tampered"
                tampered_events = result_data[0].get("tampered_events", []) if result_data else []
                add_activity(state, f"Tampering detected for event IDs: {tampered_events}")
                if result_data[0].get("snapshot"):
                    add_activity(state, f"Affected snapshots: {result_data[0]['snapshot']}")
            elif status == "blockchain_unavailable":
                output = "Running verification...\n\nBlockchain connection unavailable"
                result = "blockchain_unavailable"
                add_activity(state, "Blockchain anchor unavailable during verification")
                friendly_error = friendly_error_info(
                    output,
                    fallback_title="Blockchain anchor unavailable",
                    fallback_message="Verification could not query blockchain anchor data.",
                )
            else:
                output = f"Running verification...\n\nError: {result_data}"
                result = "error"
                add_activity(state, "Verification error")
                friendly_error = friendly_error_info(
                    output,
                    fallback_title="Verification command failed",
                    fallback_message="The verification process did not complete successfully.",
                )
            
            parsed = {
                "status": status.upper(),
                "tampered_events": tampered_events,
                "tampered_snapshots": result_data[0].get("tampered_snapshots", []) if result_data else [],
            }
            
        except Exception as e:
            output = f"Running verification...\n\nError: {str(e)}"
            parsed = {
                "status": "ERROR",
                "tampered_events": [],
                "tampered_snapshots": [],
            }
            result = "error"
            add_activity(state, "Verification error")
            friendly_error = friendly_error_info(
                output,
                fallback_title="Verification command failed",
                fallback_message="The verification process did not complete successfully.",
            )

        state["status"] = parsed["status"]
        state["alerts"] = parsed["tampered_events"]
        state["tampered_snapshots"] = parsed.get("tampered_snapshots", [])
        state["monitor_running"] = current_monitor_running()
        append_command_log(
            state,
            "verification",
            f"Verification run ({parsed['status']})",
            output,
        )
        save_state(state)
        banner = verification_banner(parsed["status"], tampered_events)

    return render_template(
        "verify.html",
        state=state,
        snapshots=latest_snapshot_rows(20, state=state),
        result=result,
        tampered_events=tampered_events,
        output=output,
        banner=banner,
        friendly_error=friendly_error,
    )


@app.route("/baselines", methods=["GET", "POST"])
@app.route("/setup", methods=["GET", "POST"])
def baselines():
    state = load_state()
    result = None
    output_setup = ""
    output_snapshot = ""
    friendly_error = None

    if request.method == "POST":
        baseline = baseline_create()

        if baseline["setup"] is not None:
            output_setup = (baseline["setup"].stdout or "") + ("\n" + baseline["setup"].stderr if baseline["setup"].stderr else "")
            append_command_log(state, "baseline", "Baseline setup command", output_setup)

        if baseline["snapshot"] is not None:
            output_snapshot = (baseline["snapshot"].stdout or "") + ("\n" + baseline["snapshot"].stderr if baseline["snapshot"].stderr else "")
            append_command_log(state, "snapshot", "Snapshot creation command", output_snapshot)

        if baseline["ok"]:
            result = "success"
            info = baseline.get("snapshot_info", {})
            state["merkle_root"] = info.get("merkle_root")
            state["event_count"] = info.get("event_count", 0)
            snapshots = latest_snapshot_rows(1, state=state)
            state["last_snapshot"] = snapshots[0]["snapshot_name"] if snapshots else None
            add_activity(state, "Snapshot created")
            if info.get("merkle_root"):
                add_activity(state, f"Merkle root generated ({short_hash(info['merkle_root'])})")
            add_activity(state, "Blockchain anchor recorded")
        else:
            result = "error"
            add_activity(state, "Failed to create baseline")
            friendly_error = friendly_error_info(
                f"{output_setup}\n{output_snapshot}",
                fallback_title="Baseline creation failed",
                fallback_message="Setup/snapshot pipeline could not complete.",
            )

        state["monitor_running"] = current_monitor_running()
        save_state(state)

    snapshots = latest_snapshot_rows(100, state=state)
    return render_template(
        "baselines.html",
        state=state,
        result=result,
        output_setup=output_setup,
        output_snapshot=output_snapshot,
        friendly_error=friendly_error,
        snapshots=snapshots,
        latest_snapshot=snapshots[0] if snapshots else None,
        scheduler=state.get("scheduler", {}),
        active_tab="create",
    )


@app.route("/monitor")
def monitor():
    state = load_state()
    state["monitor_running"] = current_monitor_running()
    save_state(state)
    return render_template("monitor.html", state=state)


@app.route("/activity")
def activity():
    state = load_state()
    state["monitor_running"] = current_monitor_running()
    return render_template("activity.html", state=state)


@app.route("/settings")
def settings_page():
    state = load_state()
    return render_template(
        "settings.html",
        state=state,
        scheduler=state.get("scheduler", {}),
        snapshots=latest_snapshot_rows(100, state=state),
    )


@app.route("/refresh")
def refresh_page():
    state = load_state()
    snapshots = latest_snapshot_rows(100, state=state)
    return render_template(
        "baselines.html",
        state=state,
        result=None,
        output_setup="",
        output_snapshot="",
        friendly_error=None,
        snapshots=snapshots,
        latest_snapshot=snapshots[0] if snapshots else None,
        scheduler=state.get("scheduler", {}),
        active_tab="refresh",
    )


@app.route("/api/status")
def api_status():
    state = load_state()
    state["monitor_running"] = current_monitor_running()
    save_state(state)

    return jsonify(
        {
            "status": state.get("status", "IDLE"),
            "monitor_running": state.get("monitor_running", False),
            "alerts": state.get("alerts", []),
            "last_snapshot": state.get("last_snapshot"),
            "event_count": state.get("event_count", 0),
            "merkle_root": state.get("merkle_root"),
            "recent_activity": state.get("recent_activity", []),
            "tampered_snapshots": state.get("tampered_snapshots", []),
            "command_logs": state.get("command_logs", {}),
            "scheduler": state.get("scheduler", {}),
            "updated_at": state.get("updated_at"),
        }
    )


@app.route("/api/monitor/start", methods=["POST"])
def api_monitor_start():
    global MONITOR_PROC
    state = load_state()

    if current_monitor_running():
        append_command_log(state, "monitor", "Monitor start request", "Monitor already running")
        save_state(state)
        return jsonify({"success": True, "message": "Monitor already running"})

    creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

    try:
        MONITOR_PROC = subprocess.Popen(
            [sys.executable, "main.py", "monitor"],
            cwd=str(BACKEND_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
        state["monitor_running"] = True
        add_activity(state, "Monitor started")
        append_command_log(state, "monitor", "Monitor start command", "Background monitor process started")
        save_state(state)
        return jsonify({"success": True, "message": "Monitor started"})
    except Exception as exc:
        add_activity(state, "Monitor start failed")
        append_command_log(state, "monitor", "Monitor start command", str(exc))
        save_state(state)
        return jsonify({"success": False, "message": str(exc)}), 500


@app.route("/api/monitor/stop", methods=["POST"])
def api_monitor_stop():
    global MONITOR_PROC
    state = load_state()

    if MONITOR_PROC is None or MONITOR_PROC.poll() is not None:
        MONITOR_PROC = None
        state["monitor_running"] = False
        append_command_log(state, "monitor", "Monitor stop request", "Monitor already stopped")
        save_state(state)
        return jsonify({"success": True, "message": "Monitor already stopped"})

    try:
        MONITOR_PROC.terminate()
        MONITOR_PROC.wait(timeout=5)
    except Exception:
        try:
            MONITOR_PROC.kill()
        except Exception as exc:
            return jsonify({"success": False, "message": str(exc)}), 500

    MONITOR_PROC = None
    state["monitor_running"] = False
    add_activity(state, "Monitor stopped")
    append_command_log(state, "monitor", "Monitor stop command", "Monitor process terminated")
    save_state(state)
    return jsonify({"success": True, "message": "Monitor stopped"})


@app.route("/api/monitor/status")
def api_monitor_status():
    state = load_state()
    state["monitor_running"] = current_monitor_running()
    save_state(state)
    return jsonify(
        {
            "monitor_running": state["monitor_running"],
            "status": state.get("status", "IDLE"),
            "alerts": state.get("alerts", []),
        }
    )


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    payload = request.get_json(silent=True) or {}
    refresh_source = str(payload.get("source", "manual"))
    refresh_result = execute_baseline_refresh(
        refresh_source=refresh_source,
        reschedule_on_failure=False,
    )

    response_payload = {
        "success": refresh_result["success"],
        "message": refresh_result["message"],
        "output_setup": refresh_result["output_setup"],
        "output_snapshot": refresh_result["output_snapshot"],
        "output": refresh_result["output"],
    }
    if refresh_result.get("friendly_error"):
        response_payload["friendly_error"] = refresh_result["friendly_error"]

    if refresh_result["success"]:
        return jsonify(response_payload)

    return jsonify(response_payload), refresh_result["status_code"]


@app.route("/api/scheduler/config", methods=["GET", "POST"])
def api_scheduler_config():
    state = load_state()

    if request.method == "GET":
        return jsonify({"scheduler": state.get("scheduler", {})})

    payload = request.get_json(silent=True) or {}
    enabled = bool(payload.get("enabled", False))
    interval = payload.get("interval_hours", 24)
    try:
        interval = int(interval)
    except Exception:
        interval = 24
    if interval not in {1, 6, 24}:
        interval = 24

    state["scheduler"]["enabled"] = enabled
    state["scheduler"]["interval_hours"] = interval
    state["scheduler"]["next_refresh"] = compute_next_refresh(interval) if enabled else None

    if enabled:
        add_activity(state, f"Automatic baseline refresh enabled ({interval}h)")
        append_command_log(
            state,
            "baseline",
            "Scheduler configuration",
            f"Auto refresh enabled. Interval: {interval} hour(s). Next refresh: {state['scheduler']['next_refresh']}",
        )
    else:
        add_activity(state, "Automatic baseline refresh disabled")
        append_command_log(state, "baseline", "Scheduler configuration", "Auto refresh disabled")

    save_state(state)
    return jsonify({"success": True, "scheduler": state["scheduler"]})


@app.route("/api/snapshots")
def api_snapshots():
    rows = latest_snapshot_rows(100, state=load_state())
    return jsonify({"snapshots": rows})


@app.route("/api/events/<snapshot_name>")
def api_events(snapshot_name):
    target = SNAPSHOT_DIR / f"{snapshot_name}.json"
    if not target.exists():
        return jsonify({"events": [], "error": "Snapshot not found"}), 404

    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return jsonify({"events": [], "error": "Failed to load snapshot"}), 500

    rows = []
    events = data.get("events", {}) if isinstance(data, dict) else {}
    hashes = data.get("hashes", {}) if isinstance(data, dict) else {}

    if isinstance(events, dict):
        for event_id in sorted(events.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
            payload = events.get(event_id, {})
            rows.append(
                {
                    "event_id": int(event_id) if str(event_id).isdigit() else event_id,
                    "normalized": payload.get("normalized"),
                    "hash": payload.get("hash"),
                }
            )
    elif isinstance(hashes, dict):
        for event_id in sorted(hashes.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
            rows.append(
                {
                    "event_id": int(event_id) if str(event_id).isdigit() else event_id,
                    "normalized": None,
                    "hash": hashes.get(event_id),
                }
            )

    return jsonify({"events": rows})


@app.route("/favicon.ico")
def favicon():
    return redirect(url_for("serve_css", filename="style.css"))


if __name__ == "__main__":
    ssl_context = resolve_ssl_context()
    ensure_scheduler_worker_started()
    app.run(host="0.0.0.0", port=5000, debug=False, ssl_context=ssl_context)
