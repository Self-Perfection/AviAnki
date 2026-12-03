# 0033 — New cards carry the species' rank as their position (`due`)

**Status:** Proposed, 2026-12-03

## Context

A new card's `due` is its position in Anki's new-card queue. Decks were written with `due = 0` on every card, so the study order rested on a tie-break: Anki then falls back to the card id, which happens to follow the order the notes were written in (rank order). That breaks in three ways:

- Any reordering in Anki (a "random" gather order, Reposition, Shuffle) loses the rank order for good: there is nothing to sort back by.
- A later build that adds species (Standard, then Everything; a later catalog with new species; the next part of a split web build) puts every added species after all the existing ones, whatever its rank.
- The order of a deck is not visible anywhere: the browser's Due column shows the same "New #0" for every card.

Checked with Anki's own backend (26.09): the `.apkg` importer keeps an incoming new card's `due` as written, and a re-import that updates an existing note leaves that note's cards' `due` alone (updates touch fields, not scheduling).

## Decision

- Every card of a species gets `due = <the species' 1-based place in the deck's species list>`. All card types of one species share it; Anki breaks the tie by card id, so a species' cards keep the card-type order.
- `plan_notes` / `planNotes` give each planned note this `position`; a later part of a split build counts on from the earlier parts (`first_position` / `firstPosition`), so the parts together number the species exactly as one build would.
- The CLI and the browser write the same value, and the equivalence tests compare it.

The identity (ADR 0009) is untouched: `due` is scheduling data, not part of a note's identity.

## Consequences

- New cards are studied in rank order whatever the deck options' gather order is, and Reposition can always restore it by sorting on Due.
- Species added by a later build take their rank among the cards not yet studied, instead of going to the end.
- Positions already in a collection are never rewritten by a re-import, so a learner's own repositioning survives.
- Positions start at 1 in every AviAnki build, so they overlap other decks' positions. Only someone who studies several decks together, from a parent deck ordered by position, sees the decks interleave.
