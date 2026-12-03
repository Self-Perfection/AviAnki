"""`avianki --ebird CODE --barchart FILE --include ... --name-locale ...` end to end, offline."""

from __future__ import annotations

import pytest
from barchart_fakes import EXPORT, LocaleSession
from cli_fakes import deck_info, read_apkg, run_cli
from ebird_fakes import install


def _standard(monkeypatch, n):
    """A smaller Standard tier, both where the CLI asks adhoc to stop and where selection cuts."""
    monkeypatch.setattr("avianki.deck.build.STANDARD_LIMIT", n)
    monkeypatch.setattr("avianki.cli.STANDARD_LIMIT", n)


def _cards(path):
    conn, _ = read_apkg(path)
    try:
        rows = conn.execute("SELECT n.flds, c.due FROM cards c JOIN notes n ON n.id = c.nid ORDER BY c.due, c.id").fetchall()
    finally:
        conn.close()
    return [(f.split("\x1f")[0], f.split("\x1f")[1], due) for f, due in rows]


def test_a_barchart_deck_needs_no_key_and_has_russian_names_the_include_and_its_recipe(tmp_path, monkeypatch, capsys):
    install(monkeypatch, session=LocaleSession())
    export = tmp_path / "ebird_PT-13_barchart.txt"
    export.write_text(EXPORT, encoding="utf-8")
    argv = ["--ebird", "PT-13", "--barchart", str(export), "--tier", "standard", "--include", "Zzyzxus fakebirdus",
            "--name-locale", "ru", "--audio-gap", "2", "-o", "d.apkg"]
    _standard(monkeypatch, 2)
    r = run_cli(argv, tmp_path, monkeypatch, capsys, env={"EBIRD_API_KEY": None})
    assert r.code == 0, r.err
    cards = _cards(tmp_path / "d.apkg")
    names = [name for _sid, name, _due in cards]
    assert "Странствующий дрозд" in names and "Домовый крапивник" in names
    assert {sid for sid, _n, _d in cards} == {"turdus-migratorius", "troglodytes-aedon", "zzyzxus-fakebirdus"}
    # positions: robin 1, wren 2, the included bird 3; each audio card 2 later
    dues = sorted({(sid, due) for sid, _n, due in cards})
    assert ("turdus-migratorius", 1) in dues and ("turdus-migratorius", 3) in dues
    assert ("zzyzxus-fakebirdus", 3) in dues
    desc = deck_info(tmp_path / "d.apkg")[0]["desc"]
    assert "avianki --ebird PT-13 --barchart" in desc and "--include &#x27;Zzyzxus fakebirdus&#x27;" in desc
    assert "ebird_PT-13_barchart.txt: sha256" in desc


def test_barchart_include_and_name_locale_need_ebird(tmp_path, monkeypatch, capsys):
    for extra in (["--barchart", "x.txt"], ["--include", "Strix aluco"], ["--first", "Strix aluco"], ["--name-locale", "ru"]):
        with pytest.raises(SystemExit) as exc:
            run_cli(["us-ma", *extra], tmp_path, monkeypatch, capsys)
        assert exc.value.code == 2
        assert "only with --ebird" in capsys.readouterr().err


def test_first_puts_a_species_at_position_1_even_from_past_the_cut(tmp_path, monkeypatch, capsys):
    install(monkeypatch, session=LocaleSession())
    export = tmp_path / "export.txt"
    export.write_text(EXPORT, encoding="utf-8")
    _standard(monkeypatch, 2)
    r = run_cli(["--ebird", "PT-13", "--barchart", str(export), "--first", "Zzyzxus fakebirdus", "--audio-gap", "0",
                 "-o", "d.apkg"], tmp_path, monkeypatch, capsys, env={"EBIRD_API_KEY": None})
    assert r.code == 0, r.err
    order = []
    for sid, _name, due in _cards(tmp_path / "d.apkg"):
        if sid not in order:
            order.append(sid)
        assert due == order.index(sid) + 1
    assert order == ["zzyzxus-fakebirdus", "turdus-migratorius", "troglodytes-aedon"]
