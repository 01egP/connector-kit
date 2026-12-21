"""models: fill fields of records with AI through an enricher fork.

Ready in 0.1: the `pileorder` fork (jobs built as files, run through the pileorder CLI, cost from
`pileorder status --json`) and a `fake` fork with scripted answers for tests. Both keep the same job folder
contract and flag answers the same way: `other`, `not_in_list`, `invalid`, `model_flag`.
Planned for a later version: direct model calls.
"""

from connector_kit.capabilities.models.fake import FakeEnricher, Say
from connector_kit.capabilities.models.job import FLAGS, INVALID, MODEL_FLAG, NOT_IN_LIST, OTHER, read_meta
from connector_kit.capabilities.models.pileorder import PileorderEnricher, default_command

__all__ = [
    "FLAGS",
    "INVALID",
    "MODEL_FLAG",
    "NOT_IN_LIST",
    "OTHER",
    "FakeEnricher",
    "PileorderEnricher",
    "Say",
    "default_command",
    "read_meta",
]
