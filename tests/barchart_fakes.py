"""Offline fakes for ``--barchart``: an ebird.org/barchart export and the keyless taxonomy."""

from __future__ import annotations

from ebird_fakes import TAXA, EbirdSession, _Reply

RU = {"amerob": "Странствующий дрозд", "houwre": "Домовый крапивник", "blujay": "Голубая сойка"}


def _row(name: str, sci: str, weeks: list[float]) -> str:
    return f'{name} (<em class="sci">{sci}</em>)\t' + "\t".join(str(w) for w in weeks) + "\t"


# Two weeks; the second has three times the checklists, so it weighs three times as much.
EXPORT = "\n".join(
    [
        "Frequency of observations in the selected location(s).:",
        "Number of taxa: \t5",
        "",
        "Sample Size:\t100.0\t300.0\t",
        "",
        _row("Голубая сойка", "Cyanocitta cristata", [0.1, 0.1]),  # 0.1
        _row("Дрозд", "Turdus migratorius", [0.0, 0.4]),  # 0.3
        _row("Гибрид", "Turdus x Troglodytes", [0.9, 0.9]),  # not a species
        _row("Крапивник", "Troglodytes aedon", [0.8, 0.0]),  # 0.2
        _row("Птичка", "Zzyzxus fakebirdus", [0.04, 0.0]),  # 0.01
    ]
)


class LocaleSession(EbirdSession):
    """The keyless taxonomy: the whole list (English) or some codes in a locale."""

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers or {}))
        if "spplist" in url:
            raise AssertionError("--barchart must not ask eBird for the species list")
        params = params or {}
        taxa = TAXA
        if params.get("locale") == "ru":
            taxa = [{**t, "comName": RU.get(t["speciesCode"], t["comName"])} for t in TAXA]
        if "species" in params:
            wanted = set(params["species"].split(","))
            taxa = [t for t in taxa if t["speciesCode"] in wanted]
        return _Reply(taxa)
