"""The `csv` fork for the Shopify product import CSV.

One record per product: rows are grouped by the handle column, product-level columns are read from the first row
of a group, variant and image rows follow it. The file is written back byte for byte: a row whose cells did not
change keeps its original text (quoting, line ending, everything); only a changed row is serialized again.

Header names: Shopify renamed some columns and still imports the old names. The reader resolves either through
`ALIASES` (current name -> old names, case ignored), records speak current names, and the writer keeps the
input's own header (an old export stays old).
"""

from __future__ import annotations

import csv
import io
import os
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from connector_kit.core import ConfigError, Record, Records, Table

HANDLE = "URL handle"

ALIASES: Mapping[str, tuple[str, ...]] = {
    HANDLE: ("Handle",),
    "Description": ("Body (HTML)",),
}
"""Current column name -> older names Shopify still imports."""

FORBIDDEN = frozenset({"category"})
"""Columns never written: Shopify imports `Category` as a collection, the taxonomy goes to `Product category`."""

ONCE = (HANDLE, "Title", "Description", "Vendor", "Product category", "Type", "Tags")
"""Columns the kit reads or writes: with two of the same name there is no telling which one is meant."""

BOM = "\ufeff"


@dataclass(frozen=True)
class _Row:
    raw: str
    """The row's original text, line ending included (several lines for a quoted multi-line cell)."""
    cells: tuple[str, ...]
    """Parsed cells; empty for a blank line."""
    record_id: str | None
    """The product this row belongs to; None for a blank line or a row without a handle."""
    first: bool
    """The first row of its product (the one that carries product-level columns)."""


@dataclass(frozen=True)
class _Layout:
    """What the writer needs to put the file back as it was. Opaque outside this module."""

    rows: tuple[_Row, ...]
    """Data rows; the header row is rows[0]."""
    columns: Mapping[str, int]
    """Resolved name (current name for aliased columns, header text otherwise) -> column index."""
    bom: bool
    delimiter: str
    quote_all: bool
    newline: str


def resolve(header: Sequence[str]) -> dict[str, int]:
    """Map each column to its index under its current name; case is ignored for aliased and known names."""
    by_fold: dict[str, int] = {}
    for i, name in enumerate(header):
        by_fold.setdefault(name.strip().casefold(), i)
    columns = {name: i for i, name in enumerate(header)}
    for current, old in ALIASES.items():
        for candidate in (current, *old):
            idx = by_fold.get(candidate.casefold())
            if idx is not None:
                columns.pop(header[idx], None)
                columns[current] = idx
                break
    return columns


def find_column(table: Table, name: str) -> str | None:
    """The header text in `table` for a column known by `name` (current or old, any case); None if absent."""
    layout = _layout(table)
    idx = layout.columns.get(name)
    if idx is None:
        folded = name.strip().casefold()
        idx = next((i for i, h in enumerate(table.header) if h.strip().casefold() == folded), None)
    return None if idx is None else table.header[idx]


def added_columns(table: Table, updates: Mapping[str, Mapping[str, str]]) -> dict[str, int]:
    """Columns `write` would add for `updates` -> how many products get a blank cell in them.

    It matters to whoever imports the file: a blank cell clears the value stored in Shopify on an overwrite import.
    """
    filled: dict[str, int] = {}
    for fields in updates.values():
        for name, value in fields.items():
            if value.strip() and find_column(table, name) is None:
                filled[name] = filled.get(name, 0) + 1
    return {name: len(table.records) - n for name, n in filled.items()}


def rows_read(table: Table) -> int:
    """Data rows in the file (variant and image rows included, blank lines not)."""
    return sum(1 for r in _layout(table).rows[1:] if r.cells)


class ShopifyCsv:
    """Reader and Writer of the Shopify product import CSV."""

    name = "csv"

    def read(self, path: Path) -> Table:
        data = Path(path).read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ConfigError(
                f"{path}: not UTF-8 text (byte {e.start}); export the CSV from Shopify or save it as UTF-8"
            ) from None
        bom = text.startswith(BOM)
        if bom:
            text = text[1:]
        if not text.strip():
            raise ConfigError(f"{path}: the file is empty")

        delimiter = _delimiter(text)
        raw_rows = list(_split(text, delimiter))
        _, header_raw, header = raw_rows[0]
        if any(not h.strip() for h in header):
            raise ConfigError(f"{path}: the header has an empty column name")
        repeated = _repeated(header)
        if repeated is not None:
            raise ConfigError(f"{path}: column '{repeated}' is in the header twice; remove or rename one of them")
        columns = resolve(header)
        if HANDLE not in columns:
            raise ConfigError(
                f"{path}: no handle column; a Shopify product CSV has '{HANDLE}' (or the older 'Handle')"
            )
        h = columns[HANDLE]

        rows = [_Row(header_raw, tuple(header), None, False)]
        first_rows: dict[str, tuple[str, ...]] = {}
        for line, raw, cells in raw_rows[1:]:
            if any(c.strip() for c in cells[len(header) :]):
                raise ConfigError(
                    f"{path}: line {line} has more cells than the header, so its values may be in the wrong columns; "
                    f"a text with '{delimiter}' in it must be in quotes"
                )
            handle = cells[h].strip() if len(cells) > h else ""
            if not cells or not handle:
                rows.append(_Row(raw, tuple(cells), None, False))
                continue
            first = handle not in first_rows
            if first:
                first_rows[handle] = tuple(cells)
            rows.append(_Row(raw, tuple(cells), handle, first))

        names = {i: name for name, i in columns.items()}
        records = Records(
            tuple(
                Record(handle, {names[i]: (cells[i] if i < len(cells) else "") for i in names})
                for handle, cells in first_rows.items()
            )
        )
        layout = _Layout(
            rows=tuple(rows),
            columns=columns,
            bom=bom,
            delimiter=delimiter,
            quote_all=_quoted_all(header_raw, header, delimiter),
            newline=_newline(header_raw),
        )
        return Table(header=tuple(header), records=records, handle=layout)

    def write(self, table: Table, updates: Mapping[str, Mapping[str, str]], path: Path) -> None:
        """Write `table` to `path`, changing only `updates` (product handle -> column -> value) on product rows.

        Columns are named as the reader names them (current names) or as in the header. A missing column is
        added at the end only if some product gets a non-empty value in it: on an overwrite import Shopify
        blanks the stored value of a blank cell, but leaves a missing column alone.
        """
        layout = _layout(table)
        header = list(table.header)
        unknown = [rid for rid in updates if table.records.get(rid) is None]
        if unknown:
            raise ValueError(f"no such product: {', '.join(sorted(unknown)[:5])}")

        index: dict[str, int] = {}
        added: list[str] = []
        for fields in updates.values():
            for name, value in fields.items():
                if name in index or name in added:
                    continue
                if name.strip().casefold() in FORBIDDEN:
                    raise ValueError(
                        f"column '{name}' is never written: Shopify imports it as a collection; "
                        "use 'Product category'"
                    )
                existing = find_column(table, name)
                if existing is not None:
                    index[name] = header.index(existing)
                elif value.strip():
                    added.append(name)
        for name in added:
            index[name] = len(header)
            header.append(name)

        out: list[str] = []
        for n, row in enumerate(layout.rows):
            if n == 0:
                out.append(self._line(layout, header, row) if added else row.raw)
                continue
            changes = updates.get(row.record_id or "", {}) if row.first else {}
            cells = list(row.cells)
            changed = False
            if row.cells:
                cells += [""] * (len(header) - len(cells)) if added else []
                for name, value in changes.items():
                    i = index.get(name)
                    if i is None:
                        continue
                    if i >= len(cells):
                        cells += [""] * (i + 1 - len(cells))
                    if cells[i] != value:
                        cells[i] = value
                        changed = True
            if changed or (added and row.cells):
                out.append(self._line(layout, cells, row))
            else:
                out.append(row.raw)

        text = (BOM if layout.bom else "") + "".join(out)
        _atomic_write(Path(path), text.encode("utf-8"))

    @staticmethod
    def _line(layout: _Layout, cells: Sequence[str], row: _Row) -> str:
        ending = _ending(row.raw)
        buf = io.StringIO()
        csv.writer(
            buf,
            delimiter=layout.delimiter,
            quoting=csv.QUOTE_ALL if layout.quote_all else csv.QUOTE_MINIMAL,
            lineterminator=ending or layout.newline,
        ).writerow(cells)
        line = buf.getvalue()
        return line if ending else line[: -len(layout.newline)]


def write_sheet(path: Path, header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    """A plain UTF-8 CSV for people (a review sheet): minimal quoting, `\\n` line endings."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    _atomic_write(Path(path), buf.getvalue().encode("utf-8"))


def read_sheet(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV with a header, as dicts; a short row gets empty cells.

    A BOM and semicolons are fine: a spreadsheet may save the sheet that way.
    """
    try:
        text = Path(path).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path}: not UTF-8 text (byte {e.start}); save it as UTF-8 CSV") from None
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    header = next(reader, None)
    if not header:
        raise ConfigError(f"{path}: the file is empty")
    return [
        {name: (row[i] if i < len(row) else "") for i, name in enumerate(header)} for row in reader if row
    ]


def _layout(table: Table) -> _Layout:
    if not isinstance(table.handle, _Layout):
        raise ValueError("this table was not read by the Shopify CSV reader")
    return table.handle


def _repeated(header: Sequence[str]) -> str | None:
    """The first header text that repeats a column of `ONCE` (case and outer spaces ignored)."""
    once = {n.casefold() for name in ONCE for n in (name, *ALIASES.get(name, ()))}
    seen: set[str] = set()
    for name in header:
        key = name.strip().casefold()
        if key in seen and key in once:
            return name.strip()
        seen.add(key)
    return None


def _split(text: str, delimiter: str) -> Iterator[tuple[int, str, list[str]]]:
    """Parse rows; each comes with the number of its first line and its exact original text."""
    consumed: list[str] = []
    line_no = 1

    def lines() -> Iterator[str]:
        for line in io.StringIO(text, newline=""):
            consumed.append(line)
            yield line

    try:
        for cells in csv.reader(lines(), delimiter=delimiter, strict=True):
            raw = "".join(consumed)
            first_line = line_no
            line_no += len(consumed)
            consumed.clear()
            yield first_line, raw, cells
    except csv.Error as e:
        raise ConfigError(f"the CSV cannot be read: {e}") from None


def _delimiter(text: str) -> str:
    """Shopify writes commas; a spreadsheet resave may use semicolons. Decided by the header line."""
    head = text.split("\n", 1)[0]
    return ";" if head.count(";") > head.count(",") else ","


def _quoted_all(raw: str, cells: Sequence[str], delimiter: str) -> bool:
    body = raw.rstrip("\r\n")
    return bool(cells) and body.startswith('"') and body.count(f'"{delimiter}"') >= len(cells) - 1


def _ending(raw: str) -> str:
    if raw.endswith("\r\n"):
        return "\r\n"
    if raw.endswith("\n") or raw.endswith("\r"):
        return raw[-1]
    return ""


def _newline(header_raw: str) -> str:
    return _ending(header_raw) or "\n"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
