"""consensus: compare answers of several sources on one field and give a verdict per record.

Ready in 0.1. Knows nothing about trees or models; speaks only `core` types.
"""

from connector_kit.capabilities.consensus.verdicts import decide, same

__all__ = ["decide", "same"]
