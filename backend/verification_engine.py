import os
import json

from hashing_engine import hash_event
from merkle_tree import (
    build_merkle_tree,
    generate_merkle_proof,
    compute_root_from_proof,
    verify_merkle_proof,
)

from blockchain_interface import (
    connect_to_blockchain,
    compile_contract,
    attach_to_contract,
    get_log_hash,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
CONTRACT_ADDRESS_FILE = os.path.join(BASE_DIR, "contract_address.txt")


def load_snapshot_data(snapshot_name):
    """
    Load snapshot JSON for a given snapshot name.
    """

    path = os.path.join(SNAPSHOT_DIR, f"{snapshot_name}.json")

    if not os.path.exists(path):
        return None

    with open(path, "r") as f:
        return json.load(f)


def normalize_hex(value):
    """
    Normalize a hash-like value into lowercase hex without 0x prefix.
    """

    if value is None:
        return None

    if isinstance(value, str):
        value_hex = value
    elif isinstance(value, (bytes, bytearray)):
        value_hex = bytes(value).hex()
    elif hasattr(value, "hex"):
        value_hex = value.hex()
    else:
        value_hex = str(value)

    value_hex = value_hex.lower()

    if value_hex.startswith("0x"):
        value_hex = value_hex[2:]

    if not value_hex:
        return None

    return value_hex


def canonicalize_normalized(normalized_event):
    """
    Convert normalized event payload into canonical JSON string.
    """

    if normalized_event is None:
        return None

    if isinstance(normalized_event, dict):
        return json.dumps(normalized_event, sort_keys=True, separators=(",", ":"))

    if isinstance(normalized_event, str):
        return normalized_event

    return None


def extract_entries(snapshot_data):
    """
    Extract snapshot event entries in a backward compatible way.

    Returns list of:
    {
      "record_id": str,
      "normalized": str|None,
      "stored_hash": str|None
    }
    """

    entries = []

    if not snapshot_data:
        return entries

    # New format:
    # {
    #   "metadata": {...},
    #   "events": {
    #       "record_id": {"normalized": {...}, "hash": "..."}
    #   }
    # }
    events_map = snapshot_data.get("events") if isinstance(snapshot_data, dict) else None

    if isinstance(events_map, dict):
        for record_id, payload in events_map.items():

            if not isinstance(payload, dict):
                continue

            entries.append(
                {
                    "record_id": str(record_id),
                    "normalized": canonicalize_normalized(payload.get("normalized")),
                    "stored_hash": normalize_hex(payload.get("hash")),
                }
            )

        if entries:
            return entries

    # Older format:
    # {
    #   "metadata": {...},
    #   "hashes": {"record_id": "hash"}
    # }
    hashes_map = snapshot_data.get("hashes") if isinstance(snapshot_data, dict) else None

    if isinstance(hashes_map, dict):
        for record_id, event_hash in hashes_map.items():
            entries.append(
                {
                    "record_id": str(record_id),
                    "normalized": None,
                    "stored_hash": normalize_hex(event_hash),
                }
            )

        if entries:
            return entries

    # Legacy hash-only dict:
    # {"record_id": "hash"}
    if isinstance(snapshot_data, dict):
        reserved = {"metadata", "events", "hashes"}

        for key, value in snapshot_data.items():
            if key in reserved:
                continue

            if isinstance(value, str):
                entries.append(
                    {
                        "record_id": str(key),
                        "normalized": None,
                        "stored_hash": normalize_hex(value),
                    }
                )

        if entries:
            return entries

    # Very old list variants.
    if isinstance(snapshot_data, list):

        if all(isinstance(item, str) for item in snapshot_data):
            for index, event_hash in enumerate(snapshot_data):
                entries.append(
                    {
                        "record_id": str(index),
                        "normalized": None,
                        "stored_hash": normalize_hex(event_hash),
                    }
                )
            return entries

        for item in snapshot_data:
            if not isinstance(item, dict):
                continue

            record_id = item.get("record_id")
            event_hash = item.get("hash")

            if record_id is None or event_hash is None:
                continue

            entries.append(
                {
                    "record_id": str(record_id),
                    "normalized": None,
                    "stored_hash": normalize_hex(event_hash),
                }
            )

    return entries


def sort_entries(entries):
    """
    Deterministic ordering by numeric record_id when possible.
    """

    def sort_key(entry):
        record_id = entry.get("record_id")

        try:
            return (0, int(record_id))
        except (TypeError, ValueError):
            return (1, str(record_id))

    return sorted(entries, key=sort_key)


def normalize_event_id(record_id):
    """
    Convert numeric record IDs to int for cleaner output.
    """

    try:
        return int(record_id)
    except (TypeError, ValueError):
        return str(record_id)


def verify_snapshot():
    """
    Verify all blockchain-anchored snapshots.

    Returns:
    - ("secure", [])
    - ("tampered", [{"snapshot": "...", "tampered_events": [...]}])
    - ("error", "<message>")
    """

    if not os.path.exists(CONTRACT_ADDRESS_FILE):
        return "error", "Contract address not found. Run: python main.py setup"

    web3 = connect_to_blockchain()
    abi, _ = compile_contract()

    with open(CONTRACT_ADDRESS_FILE, "r") as f:
        address = f.read().strip()

    if not address:
        return "error", "Contract address file is empty. Run: python main.py setup"

    contract = attach_to_contract(web3, abi, address)
    total_snapshots = contract.functions.logCounter().call()

    if total_snapshots == 0:
        return "secure", []

    tampered_results = []

    for log_id in range(1, total_snapshots + 1):

        snapshot_name, stored_root = get_log_hash(contract, log_id)
        stored_root_hex = normalize_hex(stored_root)

        snapshot_data = load_snapshot_data(snapshot_name)

        if snapshot_data is None:
            tampered_results.append(
                {
                    "snapshot": snapshot_name,
                    "tampered_events": ["snapshot_file_missing_or_invalid"],
                }
            )
            continue

        entries = sort_entries(extract_entries(snapshot_data))

        if not entries:
            tampered_results.append(
                {
                    "snapshot": snapshot_name,
                    "tampered_events": ["snapshot_data_empty_or_invalid"],
                }
            )
            continue

        tampered_event_ids = []
        tamper_details = []
        leaf_hashes = []
        entry_positions = {}

        for entry in entries:

            record_id = entry["record_id"]
            stored_hash = entry.get("stored_hash")

            if stored_hash is None:
                event_id = normalize_event_id(record_id)
                tampered_event_ids.append(event_id)
                tamper_details.append(
                    {
                        "event_id": event_id,
                        "reason": "stored_hash_missing",
                    }
                )
                continue

            entry_positions[record_id] = len(leaf_hashes)
            leaf_hashes.append(stored_hash)

        rebuilt_root_from_snapshot = normalize_hex(build_merkle_tree(leaf_hashes))

        if rebuilt_root_from_snapshot != stored_root_hex:
            tamper_details.append(
                {
                    "event_id": None,
                    "reason": "merkle_root_mismatch",
                    "recomputed_root": rebuilt_root_from_snapshot,
                    "stored_root": stored_root_hex,
                }
            )

        # Per-event tamper detection via hash mismatch + Merkle proof.
        for entry in entries:

            record_id = entry["record_id"]
            stored_hash = entry.get("stored_hash")
            normalized_event = entry.get("normalized")

            if stored_hash is None or normalized_event is None:
                continue

            new_hash = normalize_hex(hash_event(normalized_event))

            if new_hash == stored_hash:
                continue

            proof_index = entry_positions.get(record_id)
            proof = generate_merkle_proof(stored_hash, leaf_hashes, proof_index)

            event_id = normalize_event_id(record_id)
            tampered_event_ids.append(event_id)
            tamper_details.append(
                {
                    "event_id": event_id,
                    "reason": "hash_mismatch",
                    "original_hash": stored_hash,
                    "new_hash": new_hash,
                    "merkle_proof": proof,
                    "recomputed_root": normalize_hex(
                        compute_root_from_proof(new_hash, proof)
                    ),
                    "stored_root": stored_root_hex,
                    "proof_valid_original_hash": verify_merkle_proof(
                        stored_hash, proof, stored_root_hex
                    ),
                    "proof_valid_new_hash": verify_merkle_proof(
                        new_hash, proof, stored_root_hex
                    ),
                }
            )

        # Deduplicate while preserving deterministic order.
        deduped_event_ids = list(dict.fromkeys(tampered_event_ids))

        if deduped_event_ids or tamper_details:
            tampered_results.append(
                {
                    "snapshot": snapshot_name,
                    "status": "FAIL",
                    "tampered_events": deduped_event_ids,
                    "tamper_details": tamper_details,
                }
            )

    if tampered_results:
        return "tampered", tampered_results

    return "secure", []
