"""seeding.py — the magic dice.

Every random choice in the generator goes through this file.
Rule: never use the global `random` module anywhere else.
Always ask this file for a private dice set with a name.
"""

import hashlib
import random
from datetime import datetime

import numpy as np


def derive_seed(master_seed: int, name: str) -> int:
    """Turn (master seed, a name) into a private seed number.

    Same inputs -> same number, forever, on any computer.
    Different names -> unrelated numbers.
    """
    text = f"{master_seed}:{name}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def rng_for(master_seed: int, name: str) -> random.Random:
    """A private dice set for one part of the generator.

    Examples:
        rng_for(42, "world")      -> dice for making the person cards
        rng_for(42, "doc_0317")   -> dice for document 317 only
    """
    return random.Random(derive_seed(master_seed, name))


def np_rng_for(master_seed: int, name: str) -> np.random.RandomState:
    """Same idea, for numpy (used to add noise to scanned pages).
    RandomState, not default_rng: numpy guarantees RandomState gives the same
    numbers in every numpy version; the newer Generator does not."""
    return np.random.RandomState(derive_seed(master_seed, name) % (2**32))


def weighted_choice(rng: random.Random, weights: dict[str, float]) -> str:
    """Pick one key from {"pdf": 0.18, "docx": 0.15, ...} using its weight.

    Keys are sorted first so the result never depends on dict order.
    """
    keys = sorted(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def fixed_time(iso: str) -> datetime:
    """The fake 'now' written into file metadata, so reruns are identical."""
    return datetime.fromisoformat(iso)
