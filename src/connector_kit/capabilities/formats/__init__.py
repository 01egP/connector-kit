"""formats: read a file into a `Table` and write it back changing only what was asked.

Ready in 0.1: the `csv` fork (Shopify product import CSV, one record per product, byte-identical round trip),
plus plain CSV sheets for people (`write_sheet`, `read_sheet`).
Planned for a later version: `json`, `xlsx`.
"""

from connector_kit.capabilities.formats.shopify_csv import (
    ALIASES,
    HANDLE,
    ShopifyCsv,
    added_columns,
    find_column,
    read_sheet,
    resolve,
    rows_read,
    write_sheet,
)

__all__ = [
    "ALIASES",
    "HANDLE",
    "ShopifyCsv",
    "added_columns",
    "find_column",
    "read_sheet",
    "resolve",
    "rows_read",
    "write_sheet",
]
