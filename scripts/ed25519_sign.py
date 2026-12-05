#!/usr/bin/env python3
"""Ed25519 signing primitives for the release signer.

This module is deliberately outside ``src/`` and is never bundled into the
shipped ``hydra-rpc`` script: the runtime only needs verification. Keeping the
private-key path in ``scripts/`` makes the trust boundary explicit.
"""

import hashlib
import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]
_CURVE_PATH = ROOT / "src" / "ed25519.py"
_spec = importlib.util.spec_from_file_location(
    "hydra_rpc_ed25519_curve", _CURVE_PATH
)
ed25519 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ed25519)

ED25519_SEED_SIZE = ed25519.ED25519_SEED_SIZE


def ed25519_public_key(seed):
    if len(seed) != ED25519_SEED_SIZE:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    return ed25519._ed_encode_point(
        ed25519._ed_scalarmult(
            ed25519._ED_BASE, ed25519._ed_scalar_from_digest(digest)
        )
    )


def ed25519_sign(message, seed):
    if len(seed) != ED25519_SEED_SIZE:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = ed25519._ed_scalar_from_digest(digest)
    public_key = ed25519._ed_encode_point(
        ed25519._ed_scalarmult(ed25519._ED_BASE, scalar)
    )
    r = ed25519._ed_hint(digest[32:64] + message)
    encoded_r = ed25519._ed_encode_point(
        ed25519._ed_scalarmult(ed25519._ED_BASE, r)
    )
    k = ed25519._ed_hint(encoded_r + public_key + message)
    s = (r + k * scalar) % ed25519._ED_L
    return encoded_r + s.to_bytes(32, "little")
