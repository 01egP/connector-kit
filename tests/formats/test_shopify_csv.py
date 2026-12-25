"""Shopify product CSV: one record per product, header aliases, byte-identical round trip, careful writes."""

from __future__ import annotations

from pathlib import Path

import pytest

from connector_kit.capabilities.formats import (
    ShopifyCsv,
    added_columns,
    find_column,
    read_sheet,
    rows_read,
    write_sheet,
)
from connector_kit.core import ConfigError

CURRENT = (
    "URL handle,Title,Description,Vendor,Product category,Type,Tags,Option1 value,Variant SKU,Image src\n"
    'linen-shirt,Linen shirt,"<p>Breathable linen,</p>\n<p>relaxed fit.</p>",Acme,,,,S,LS-S,https://x/1.jpg\n'
    "linen-shirt,,,,,,,M,LS-M,\n"
    "linen-shirt,,,,,,,,,https://x/2.jpg\n"
    'mug,Stoneware mug,"A ""big"" mug",Acme,Home & Garden > Kitchen & Dining,Mugs,"ceramic, kitchen",,MUG-1,\n'
)

OLD = (
    "\ufeffHandle,Title,Body (HTML),Vendor,Type,Tags,Variant SKU\r\n"
    "kettle,Steel kettle,<b>1.7 l</b>,Acme,,,K-1\r\n"
    "kettle,,,,,,K-2\r\n"
    "\r\n"
    "lamp,Desk lamp,,Lumo,Lamps,,L-1"
)

QUOTED = '"Handle","Title","Type"\r\n"cup","Cup",""\r\n"cup","",""\r\n'


@pytest.fixture
def csv_path(tmp_path: Path):
    def make(text: str, name: str = "products.csv") -> Path:
        path = tmp_path / name
        path.write_bytes(text.encode("utf-8"))
        return path

    return make


@pytest.mark.parametrize("text", [CURRENT, OLD, QUOTED], ids=["current", "old-bom-crlf", "quote-all"])
def test_round_trip_without_changes_is_byte_identical(csv_path, tmp_path: Path, text: str) -> None:
    src = csv_path(text)
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(fmt.read(src), {}, out)
    assert out.read_bytes() == src.read_bytes()


def test_one_record_per_product_from_its_first_row(csv_path) -> None:
    table = ShopifyCsv().read(csv_path(CURRENT))
    assert table.records.ids() == ("linen-shirt", "mug")
    shirt = table.records.get("linen-shirt")
    assert shirt is not None
    assert shirt.fields["Title"] == "Linen shirt"
    assert shirt.fields["Description"] == "<p>Breathable linen,</p>\n<p>relaxed fit.</p>"
    assert shirt.fields["Variant SKU"] == "LS-S"
    assert rows_read(table) == 4


def test_old_header_names_resolve_to_current_ones(csv_path) -> None:
    table = ShopifyCsv().read(csv_path(OLD))
    kettle = table.records.get("kettle")
    assert kettle is not None
    assert kettle.fields["URL handle"] == "kettle"
    assert kettle.fields["Description"] == "<b>1.7 l</b>"
    assert "Body (HTML)" not in kettle.fields
    assert table.header[0] == "Handle"
    assert find_column(table, "Description") == "Body (HTML)"
    assert find_column(table, "product CATEGORY") is None
    assert table.records.ids() == ("kettle", "lamp")
    assert rows_read(table) == 3


def test_write_changes_only_the_first_row_of_a_product(csv_path, tmp_path: Path) -> None:
    src = csv_path(CURRENT)
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(
        fmt.read(src),
        {
            "linen-shirt": {
                "Product category": "Apparel & Accessories > Clothing > Shirts & Tops",
                "Tags": "linen, summer",
            }
        },
        out,
    )
    before, after = src.read_text().split("\n"), out.read_text().split("\n")
    assert before[:2] == after[:2]  # header and the first line of the multi-line Description cell
    assert after[2] == '<p>relaxed fit.</p>",Acme,Apparel & Accessories > Clothing > Shirts & Tops,,"linen, summer",S,LS-S,https://x/1.jpg'
    assert before[3:] == after[3:]  # variant and image rows, the other product
    table = fmt.read(out)
    shirt = table.records.get("linen-shirt")
    assert shirt is not None and shirt.fields["Tags"] == "linen, summer"


def test_old_export_stays_old_and_keeps_bom_and_crlf(csv_path, tmp_path: Path) -> None:
    src = csv_path(OLD)
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(fmt.read(src), {"lamp": {"Description": "Brass desk lamp"}, "kettle": {"Type": "Kettles"}}, out)
    data = out.read_bytes().decode("utf-8")
    assert data.startswith("\ufeffHandle,Title,Body (HTML),")
    lines = data[1:].split("\r\n")
    assert lines[1] == "kettle,Steel kettle,<b>1.7 l</b>,Acme,Kettles,,K-1"
    assert lines[2] == "kettle,,,,,,K-2"
    assert lines[4] == "lamp,Desk lamp,Brass desk lamp,Lumo,Lamps,,L-1"  # last line, still without an ending


def test_quote_all_file_stays_quote_all(csv_path, tmp_path: Path) -> None:
    src = csv_path(QUOTED)
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(fmt.read(src), {"cup": {"Type": "Cups"}}, out)
    assert out.read_bytes().decode() == '"Handle","Title","Type"\r\n"cup","Cup","Cups"\r\n"cup","",""\r\n'


def test_missing_target_column_is_added_only_when_filled(csv_path, tmp_path: Path) -> None:
    src = csv_path(OLD)
    fmt = ShopifyCsv()
    table = fmt.read(src)

    blank = tmp_path / "blank.csv"
    fmt.write(table, {"kettle": {"Product category": ""}}, blank)
    assert blank.read_bytes() == src.read_bytes()

    filled = tmp_path / "filled.csv"
    fmt.write(table, {"kettle": {"Product category": "Home & Garden > Kitchen & Dining > Kettles"}}, filled)
    lines = filled.read_bytes().decode("utf-8")[1:].split("\r\n")
    assert lines[0].endswith(",Variant SKU,Product category")
    assert lines[1].endswith(",K-1,Home & Garden > Kitchen & Dining > Kettles")
    assert lines[2] == "kettle,,,,,,K-2,"
    assert lines[3] == ""  # a blank line stays blank
    assert lines[4] == "lamp,Desk lamp,,Lumo,Lamps,,L-1,"


def test_category_column_is_never_written(csv_path, tmp_path: Path) -> None:
    fmt = ShopifyCsv()
    table = fmt.read(csv_path(CURRENT))
    with pytest.raises(ValueError, match="collection"):
        fmt.write(table, {"mug": {"Category": "Mugs"}}, tmp_path / "out.csv")


def test_unknown_product_is_refused(csv_path, tmp_path: Path) -> None:
    fmt = ShopifyCsv()
    with pytest.raises(ValueError, match="no such product"):
        fmt.write(fmt.read(csv_path(CURRENT)), {"ghost": {"Type": "x"}}, tmp_path / "out.csv")


def test_semicolon_resave_round_trips(csv_path, tmp_path: Path) -> None:
    src = csv_path("Handle;Title;Type\nhat;Wool hat;\n")
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(fmt.read(src), {"hat": {"Type": "Hats"}}, out)
    assert out.read_text() == "Handle;Title;Type\nhat;Wool hat;Hats\n"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Title,Vendor\nHat,Acme\n", "no handle column"),
        ("", "empty"),
        ("Handle,,Title\nhat,,Hat\n", "empty column name"),
        ('Handle,Title\nhat,"never closed\n', "cannot be read"),
        ('Handle,Title,Vendor\nmug,"two\nlines",Acme\nhat,Hat, red,Acme\n', "line 4 has more cells than the header"),
        ("Handle,Title,Vendor\n,Hat, red,Acme\n", "line 2 has more cells than the header"),
        ("Handle,Type,Title,Type\nhat,Hats,Hat,\n", "column 'Type' is in the header twice"),
        ("Handle,Tags,Title,tags \nhat,wool,Hat,\n", "column 'tags' is in the header twice"),
        ("Handle,Title,handle\nhat,Hat,cap\n", "column 'handle' is in the header twice"),
    ],
)
def test_bad_files_are_config_errors(csv_path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        ShopifyCsv().read(csv_path(text))


def test_not_utf8_is_a_config_error(tmp_path: Path) -> None:
    path = tmp_path / "latin.csv"
    path.write_bytes("Handle,Title\nhat,Café\n".encode("cp1252"))
    with pytest.raises(ConfigError, match="not UTF-8"):
        ShopifyCsv().read(path)


def test_sheet_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "review.csv"
    write_sheet(path, ["handle", "final"], [["mug", 'A "big", mug'], ["hat"]])
    assert read_sheet(path) == [{"handle": "mug", "final": 'A "big", mug'}, {"handle": "hat", "final": ""}]


def test_blank_cells_past_the_header_are_fine(csv_path, tmp_path: Path) -> None:
    src = csv_path("Handle,Title\nhat,Hat,,\nmug,Mug\n")
    fmt = ShopifyCsv()
    out = tmp_path / "out.csv"
    fmt.write(fmt.read(src), {}, out)
    assert out.read_bytes() == src.read_bytes()


def test_a_repeated_column_the_connector_does_not_use_is_fine(csv_path) -> None:
    table = ShopifyCsv().read(csv_path("Handle,Title,Note,Note\nhat,Hat,a,b\n"))
    assert table.records.ids() == ("hat",)


def test_added_columns_count_the_products_left_blank(csv_path) -> None:
    table = ShopifyCsv().read(csv_path(OLD))
    updates = {"kettle": {"Product category": "Kettles", "Type": "Kettle"}, "lamp": {"Product category": " "}}
    assert added_columns(table, updates) == {"Product category": 1}  # Type is in the file already
    assert added_columns(table, {"kettle": {"Product category": ""}}) == {}


def test_sheet_saved_with_semicolons_is_read(tmp_path: Path) -> None:
    path = tmp_path / "review.csv"
    path.write_bytes("\ufeffhandle;title;final\r\nmug;Mug, big;A > B\r\n".encode())
    assert read_sheet(path) == [{"handle": "mug", "title": "Mug, big", "final": "A > B"}]
