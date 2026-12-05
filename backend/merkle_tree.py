import hashlib


def hash_pair(left, right):
    """
    Hash two nodes together
    """

    combined = (left + right).encode("utf-8")

    return hashlib.sha256(combined).hexdigest()


def _normalize_hex(value):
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

    return value_hex


def _build_merkle_levels(hashes):
    """
    Build all tree levels from leaves to root.
    """

    if not hashes:
        return []

    levels = [hashes[:]]
    current_level = hashes[:]

    while len(current_level) > 1:

        next_level = []

        for i in range(0, len(current_level), 2):

            left = current_level[i]

            if i + 1 < len(current_level):
                right = current_level[i + 1]
            else:
                right = left

            next_level.append(hash_pair(left, right))

        levels.append(next_level)
        current_level = next_level

    return levels


def build_merkle_tree(hashes):
    """
    Build Merkle tree and return the root
    """

    if not hashes:
        # Return hash of empty string for empty tree
        import hashlib
        return hashlib.sha256(b"").hexdigest()

    levels = _build_merkle_levels(hashes)

    if not levels:
        return None

    return levels[-1][0]


def generate_merkle_proof(event_hash, all_hashes, target_index=None):
    """
    Generate a Merkle proof path for a leaf hash.

    Returns a list like:
    [
      {"position": "right", "hash": "..."},
      {"position": "left", "hash": "..."}
    ]
    """

    if not all_hashes:
        return []

    normalized_hashes = [_normalize_hex(h) for h in all_hashes]
    target_hash = _normalize_hex(event_hash)

    if target_index is not None:
        try:
            index = int(target_index)
        except (TypeError, ValueError):
            return []

        if index < 0 or index >= len(normalized_hashes):
            return []

        if normalized_hashes[index] != target_hash:
            return []
    else:
        try:
            index = normalized_hashes.index(target_hash)
        except ValueError:
            return []

    levels = _build_merkle_levels(normalized_hashes)
    proof = []

    for level in levels[:-1]:

        if index % 2 == 0:
            sibling_index = index + 1

            if sibling_index >= len(level):
                sibling_index = index

            proof.append(
                {
                    "position": "right",
                    "hash": level[sibling_index],
                }
            )
        else:
            sibling_index = index - 1
            proof.append(
                {
                    "position": "left",
                    "hash": level[sibling_index],
                }
            )

        index //= 2

    return proof


def compute_root_from_proof(leaf_hash, proof):
    """
    Recompute a root hash from a leaf hash and Merkle proof path.
    """

    current_hash = _normalize_hex(leaf_hash)

    if current_hash is None:
        return None

    for step in proof or []:

        sibling_hash = _normalize_hex(step.get("hash"))
        position = step.get("position")

        if sibling_hash is None:
            return None

        if position == "left":
            current_hash = hash_pair(sibling_hash, current_hash)
        else:
            current_hash = hash_pair(current_hash, sibling_hash)

    return current_hash


def verify_merkle_proof(leaf_hash, proof, merkle_root):
    """
    Verify a Merkle proof for a leaf hash against an expected root.
    """

    recomputed_root = compute_root_from_proof(leaf_hash, proof)
    expected_root = _normalize_hex(merkle_root)

    if recomputed_root is None or expected_root is None:
        return False

    return recomputed_root == expected_root
