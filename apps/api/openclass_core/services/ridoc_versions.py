"""File formats sharing independent document states and range proofs."""

RANGE_VERSIONS = frozenset({"3.5", "3.6", "3.7", "3.8"})
INDEPENDENT_VERSIONS = frozenset({"3.4", *RANGE_VERSIONS})
