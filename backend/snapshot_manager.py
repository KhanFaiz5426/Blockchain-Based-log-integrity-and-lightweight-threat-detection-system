import os
import json
from datetime import datetime, timedelta

from event_collector import collect_events
from normalize import normalize_events
from hashing_engine import hash_events
from merkle_tree import build_merkle_tree

from blockchain_interface import store_log_hash

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")


def save_snapshot(
    snapshot_name,
    events,
    normalized_events,
    hashes,
    merkle_root,
    start_time,
    end_time
):

    os.makedirs(SNAPSHOT_DIR, exist_ok=True)

    events_payload = {}

    for i, event in enumerate(events):
        record_id = event.get("record_id") or event.get("RecordId")

        if record_id is None:
            continue

        events_payload[str(record_id)] = {
            "normalized": json.loads(normalized_events[i]),
            "hash": hashes[i],
        }

    snapshot_payload = {
        "metadata": {
            "snapshot_name": snapshot_name,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "event_count": len(events_payload),
            "merkle_root": merkle_root,
        },
        "events": events_payload,
    }

    path = os.path.join(SNAPSHOT_DIR, f"{snapshot_name}.json")

    with open(path, "w") as f:
        json.dump(snapshot_payload, f, indent=4)


def create_snapshot(web3, contract, allow_empty=False):

    end_time = datetime.now()
    start_time = end_time - timedelta(hours=1)

    snapshot_name = "snapshot_" + end_time.strftime("%Y-%m-%dT%H-%M-%S")

    # Raises EventLogAccessDenied / EventCollectorError instead of silently
    # returning an empty list when the Security log cannot be read.
    events = collect_events(start_time, end_time, max_events=100)

    if not events and not allow_empty:
        raise RuntimeError(
            "No Security events were found in the last hour. Refusing to "
            "create and anchor an empty baseline, because an empty baseline "
            "is not a valid integrity record. Generate events and retry, or "
            "pass allow_empty=True explicitly for a test baseline."
        )

    # Stable ordering keeps Merkle roots deterministic across runs.
    events = sorted(
        events,
        key=lambda e: int(e.get("record_id") or e.get("RecordId") or 0)
    )

    normalized = normalize_events(events)

    hashes = hash_events(normalized)

    merkle_root = build_merkle_tree(hashes)

    save_snapshot(
        snapshot_name,
        events,
        normalized,
        hashes,
        merkle_root,
        start_time,
        end_time
    )

    store_log_hash(web3, contract, snapshot_name, bytes.fromhex(merkle_root))

    print("\nSnapshot stored on blockchain")
    print("Merkle root:", merkle_root)
    print("Events processed:", len(events))

    # Return values for state update
    return {
        "snapshot_name": snapshot_name,
        "merkle_root": merkle_root,
        "event_count": len(events),
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
    }
