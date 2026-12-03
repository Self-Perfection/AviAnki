"""``--ebird CODE --barchart FILE``, ``--include`` and ``--name-locale`` over fakes (no network)."""

from __future__ import annotations

from pathlib import Path

import pytest
from barchart_fakes import EXPORT, LocaleSession
from ebird_fakes import FIXTURE_CATALOG, JAY_ID, NEW_ID, ROBIN_ID, WREN_ID, install

from avianki.catalog import adhoc
from avianki.catalog.client import CatalogClient
from avianki.catalog.format import SpeciesFile
from avianki.core.http import SourceError
from avianki.sources.ebird import parse

@pytest.fixture
def catalog(tmp_path: Path) -> SpeciesFile:
    return CatalogClient(str(FIXTURE_CATALOG), cache_dir=tmp_path / "catalog-cache").species()


def build(catalog, tmp_path, **kw) -> adhoc.AdhocSpecies:
    return adhoc.build_ebird_species(
        "PT-13", api_key="", catalog_species=catalog, cache_dir=tmp_path / "cache", barchart=EXPORT, **kw
    )


def test_the_barchart_parser_weighs_weeks_by_their_checklists() -> None:
    rows = {r.sci_name: r.frequency for r in parse.barchart(EXPORT)}
    assert rows["Turdus migratorius"] == pytest.approx(0.3)
    assert rows["Troglodytes aedon"] == pytest.approx(0.2)
    assert rows["Cyanocitta cristata"] == pytest.approx(0.1)


def test_a_file_that_is_not_an_export_is_a_source_error() -> None:
    with pytest.raises(SourceError):
        parse.barchart("just some text\n")


def test_species_come_from_the_export_most_frequent_first_without_a_key(monkeypatch, tmp_path, catalog):
    session, _s, _a = install(monkeypatch, session=LocaleSession())
    got = build(catalog, tmp_path)
    assert got.species_ids == [ROBIN_ID, WREN_ID, JAY_ID, NEW_ID]
    assert all("X-eBirdApiToken" not in headers for _u, _p, headers in session.calls)


def test_include_adds_a_species_past_the_cut_at_its_place(monkeypatch, tmp_path, catalog):
    install(monkeypatch, session=LocaleSession())
    got = build(catalog, tmp_path, limit=1, include=["zzyzxus  FAKEBIRDUS", "Nonexistus nonexistus"])
    assert got.species_ids == [ROBIN_ID, NEW_ID]
    assert got.included == [NEW_ID]
    assert NEW_ID in got.entries  # built live like any other species
    assert any("Nonexistus nonexistus" in note for note in got.notes)


def test_including_a_species_already_in_the_deck_changes_nothing(monkeypatch, tmp_path, catalog):
    install(monkeypatch, session=LocaleSession())
    got = build(catalog, tmp_path, limit=2, include=["Turdus migratorius"])
    assert got.species_ids == [ROBIN_ID, WREN_ID]
    assert got.included == []


def test_name_locale_gives_every_kept_species_its_ebird_name_catalog_ones_too(monkeypatch, tmp_path, catalog):
    install(monkeypatch, session=LocaleSession())
    got = build(catalog, tmp_path, name_locale="ru")
    assert got.names[ROBIN_ID] == "Странствующий дрозд"  # a catalog species
    assert got.names[WREN_ID] == "Домовый крапивник"  # built live
    assert got.names[NEW_ID] == "Zzyzx Fakebird"  # eBird has no Russian name: its English one
