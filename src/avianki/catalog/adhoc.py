"""The upstream half of ``avianki --ebird CODE`` (ADR 0017), behind one function.

The CLI is downstream: it may not import sources, media or the pipeline (ADR 0018). ``--ebird``
needs all three, so they sit here and the CLI's one allowed crossing is `build_ebird_species`.

What it does, in order:

1. Ask eBird for the region's species, in eBird's order (`EbirdSpeciesSource`; needs a key).
2. Give each species an id: by the ``ebird_code`` column of ``species.csv`` when it is filled,
   else by scientific name, else a *transient* id minted from the scientific name and never
   written anywhere. Species that get no id (hybrids, odd names) are skipped with a note.
3. Species the catalog already has keep the catalog's media: nothing is built for them here.
4. Everything else is built live with `build_species`: the same registry, licence gate,
   processing and BirdNET check as a catalog build. That needs the ``catalog`` extra (Pillow),
   and ffmpeg plus the ``verify`` extra for audio. Missing extras are `AdhocUnavailable`
   (the message says what to install); missing audio tooling only drops the recordings.
5. Built media is written into the cache directory under its catalog name
   (``media/<hash>.webp``), the same layout `CatalogClient` uses, so the deck writer reads
   both kinds of file the same way.

A species that ends up with no photo and no recording is an absence and produces no notes.
A species a source *failed* on is reported in ``unfinished``; failure is never absence
(ADR 0007), and the caller says so.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from avianki.catalog.format import SpeciesEntry, SpeciesFile, write_media
from avianki.core.http import HttpClient
from avianki.sources.ebird import BarchartSpeciesSource, EbirdSpeciesSource, is_region_code, localized_names
from avianki.sources.registry import Registry
from avianki.taxonomy.species import SpeciesRow, SpeciesTable, load_species, mint_id

log = logging.getLogger("bird_deck")

__all__ = ["AdhocSpecies", "AdhocUnavailable", "InvalidRegionCode", "build_ebird_species"]

BATCH = 25  # species built per `build_species` call, so a progress bar can move


class AdhocUnavailable(Exception):
    """A tool this path needs is not installed. The message says exactly what to install."""


class InvalidRegionCode(ValueError):
    """The text is not an eBird region code (``US``, ``US-MA``, ``US-MA-017``)."""


@dataclass
class AdhocSpecies:
    """What `build_ebird_species` produced.

    ``species_ids`` are in eBird's order and include species the catalog already has.
    ``entries`` holds only the species built live (their names, media and credits), and
    ``media`` maps each live-built file's catalog-relative name to its local path.
    """

    species_ids: list[str] = field(default_factory=list)
    entries: dict[str, SpeciesEntry] = field(default_factory=dict)
    media: dict[str, Path] = field(default_factory=dict)
    from_catalog: int = 0  # species served from catalog media
    skipped: list[str] = field(default_factory=list)  # eBird species that could not be used, and why
    unfinished: list[str] = field(default_factory=list)  # ids a source failed on (not absence)
    notes: list[str] = field(default_factory=list)  # things the user should know about this build
    names: dict[str, str] = field(default_factory=dict)  # species id -> name in ``name_locale``
    included: list[str] = field(default_factory=list)  # ids added by ``include`` past the cut


# Hooks the tests replace (the same pattern as catalog_cli): the real client, registry and
# analyser talk to the network and load a model.


def new_client(cache_dir: Path) -> HttpClient:
    return HttpClient(cache_dir=cache_dir)


def new_registry(client: HttpClient, table: SpeciesTable) -> Registry:
    from avianki.catalog.build import make_registry

    return make_registry(client, table)


def new_analyzer() -> Any:
    """The BirdNET analyser (needs the ``verify`` extra)."""
    from avianki.media.verify import default_analyzer

    return default_analyzer()


def _identify(
    records: Iterable[Any], table: SpeciesTable
) -> tuple[list[tuple[str, SpeciesRow]], list[str], dict[str, Any]]:
    """``(id, row)`` for each eBird species in order, the species that could not be used and why,
    and the eBird record each id came from.

    ``row`` is transient when the species is not in the table.
    """
    by_code = {r.ebird_code: r for r in table if r.ebird_code}
    out: list[tuple[str, SpeciesRow]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    record_of: dict[str, Any] = {}
    for rec in records:
        row = by_code.get(rec.source_key)
        if row is None:
            try:
                row = table.by_sci_name(rec.sci_name)
            except KeyError:
                row = None
        if row is None:
            try:
                row = SpeciesRow(id=mint_id(rec.sci_name), sci_name=rec.sci_name, common_name=rec.common_name)
            except ValueError as exc:
                skipped.append(f"{rec.common_name} ({rec.sci_name}): {exc}")
                continue
        if row.id in seen:  # two eBird taxa on one species id would only make duplicate notes
            continue
        seen.add(row.id)
        record_of[row.id] = rec
        out.append((row.id, row))
    return out, skipped, record_of


def build_ebird_species(
    code: str,
    *,
    api_key: str,
    catalog_species: SpeciesFile,
    barchart: str | None = None,
    include: Sequence[str] = (),
    name_locale: str | None = None,
    cache_dir: Path,
    limit: int | None = None,
    keep: Callable[[SpeciesEntry], bool] | None = None,
    verify: bool | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> AdhocSpecies:
    """The species for an eBird region, with media for each (see the module docstring).

    ``limit`` is the Standard tier: build only as far down eBird's list as it takes to find
    N species that ``keep`` accepts, rather than every species in the region. ``keep(entry)``
    says whether a species would get a note for the chosen cards (``deck.build.has_notes``);
    left out, every species counts. Species are processed in eBird's order, so the first N
    that qualify are the same ones `select_species` will take. A window of species is built at
    a time, and never more than the number still needed, so nothing past the cut is built.
    ``verify`` is True to require BirdNET audio checks (raises
    `AdhocUnavailable` without them), False to skip live audio, and None (default) to use
    them when installed and otherwise build photos only, saying so in ``notes``.
    ``progress(done, total)`` counts species built live. Errors from eBird are
    `SourceError`s; the caller reports them.

    ``barchart`` is the text of an ebird.org/barchart export: the species and their order come from
    it (most frequent first) instead of the eBird API, and no key is needed. ``include`` names
    species (scientific names) to add past the ``limit`` cut, at their place in the list.
    ``name_locale`` (an eBird locale such as ``ru``) fills ``names`` with every kept species'
    eBird name in that language, catalog species too.
    """
    code = code.strip().upper()
    if not is_region_code(code):
        raise InvalidRegionCode(f"{code!r} is not an eBird region code (for example US, US-MA or US-MA-017)")
    client = new_client(cache_dir / "http")
    source = BarchartSpeciesSource(client, barchart) if barchart is not None else EbirdSpeciesSource(client, api_key)
    records = source.species_for(code)

    table = load_species()
    identified, skipped, record_of = _identify(records, table)
    result = AdhocSpecies(skipped=skipped)
    in_catalog = [sid in catalog_species for sid, _ in identified]
    log.info(
        "%s: %d species from eBird, %d with catalog media, %d to build live",
        code, len(identified), sum(in_catalog), len(identified) - sum(in_catalog),
    )

    def qualifies(species_id: str) -> bool:
        entry = result.entries.get(species_id) or catalog_species.entries.get(species_id)
        return entry is not None and (keep is None or keep(entry))

    live_total = len(identified) - sum(in_catalog)
    if limit is not None:
        live_total = min(live_total, limit)
    build_table: SpeciesTable | None = None
    registry: Registry | None = None
    analyzer: Any = None
    verify_audio = False
    built_live = 0
    qualified = 0
    position = 0
    def build_window(window: list[tuple[str, SpeciesRow]]) -> None:
        nonlocal build_table, registry, analyzer, verify_audio, built_live
        live = [(sid, row) for sid, row in window if sid not in catalog_species]
        result.from_catalog += len(window) - len(live)
        if live:
            try:
                from avianki.catalog.build import build_species
            except ImportError as exc:
                raise AdhocUnavailable(
                    f"some of the species in {code} are not in the catalog and building them needs "
                    "the catalog extra. Install it with: pip install 'avianki[catalog]'"
                ) from exc
            if registry is None or build_table is None:
                analyzer, verify_audio = _audio_tools(verify, result)
                build_table = SpeciesTable(table.all_rows())
                for sid, row in identified:
                    if sid not in catalog_species and row.id not in build_table:
                        build_table.add(row)  # a transient row: in memory for this build only
                registry = new_registry(client, build_table)
                if progress is not None:
                    progress(0, live_total)
            built = build_species(
                [sid for sid, _ in live], table=build_table, registry=registry, analyzer=analyzer,
                verify=verify_audio,
            )
            result.entries.update(built.species.entries)
            for name, data in built.media.items():
                written = write_media(cache_dir, data, Path(name).suffix.lstrip("."))
                result.media[written] = cache_dir / written
            result.unfinished.extend(built.report.unfinished_species)
            for failure in built.report.source_failures:
                log.warning(
                    "%s failed%s: %s", failure.source,
                    f" for {failure.species_id}" if failure.species_id else "", failure.error,
                )
            built_live += len(live)
            if progress is not None:
                progress(min(built_live, live_total), live_total)

    while position < len(identified) and (limit is None or qualified < limit):
        width = BATCH if limit is None else max(1, min(BATCH, limit - qualified))
        window = identified[position : position + width]
        position += len(window)
        build_window(window)
        qualified += sum(1 for sid, _ in window if qualifies(sid))
    taken = {sid for sid, _ in identified[:position]}

    by_sci = {" ".join(row.sci_name.lower().split()): sid for sid, row in identified}
    by_sci.update({" ".join(rec.sci_name.lower().split()): sid for sid, rec in record_of.items()})
    extra: list[tuple[str, SpeciesRow]] = []
    for name in include:
        sid = by_sci.get(" ".join(name.lower().split()))
        if sid is None:
            result.notes.append(f"--include {name!r}: not a species in the list for {code}; left out.")
        elif sid not in taken and sid not in {s for s, _ in extra}:
            extra.append(next(pair for pair in identified if pair[0] == sid))
    if extra:
        build_window(extra)
        result.included = [sid for sid, _ in extra]
        taken.update(result.included)
    result.species_ids = [sid for sid, _ in identified if sid in taken]

    if name_locale:
        codes = {sid: record_of[sid].source_key for sid in result.species_ids}
        names = localized_names(client, sorted(set(codes.values())), name_locale)
        result.names = {sid: names[c] for sid, c in codes.items() if c in names}
    return result


def _audio_tools(verify: bool | None, result: AdhocSpecies) -> tuple[Any, bool]:
    """The BirdNET analyser and whether to build live audio, per the ``verify`` policy."""
    if verify is False:
        result.notes.append("Recordings for species outside the catalog were skipped (audio checks are off).")
        return None, False
    problem: str | None = None
    analyzer: Any = None
    if shutil.which("ffmpeg") is None:
        problem = "ffmpeg is not installed (install it from ffmpeg.org, or your package manager)"
    else:
        from avianki.media.verify import VerifyUnavailable

        try:
            analyzer = new_analyzer()
            _ = analyzer.labels  # loads the model now, so a missing extra fails before any request
        except VerifyUnavailable as exc:
            problem = f"BirdNET is not available ({exc}); install it with: pip install 'avianki[verify]'"
    if problem is None:
        return analyzer, True
    if verify is True:
        raise AdhocUnavailable(f"audio checks were required but {problem}")
    result.notes.append(
        f"Recordings for species outside the catalog were skipped: {problem}. "
        "Their photos are included."
    )
    return None, False
