"""Dynamic team and league entity resolution."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher

from core.domain import Match


@dataclass(frozen=True)
class EntityCandidate:
    name: str
    kind: str
    game: str


@dataclass(frozen=True)
class EntityResolution:
    aliases: Mapping[str, tuple[str, ...]]
    ambiguous: tuple[EntityCandidate, ...] = ()
    corrected_terms: tuple[str, ...] = ()


def team_names(matches: Iterable[Match]) -> tuple[str, ...]:
    """Collect sidebar options without constructing the full alias index."""
    return tuple(
        sorted(
            {
                name
                for match in matches
                for name in (match.home_team, match.away_team)
                if name and name not in {"待定", "TBD", "未标注赛事"}
            },
            key=str.casefold,
        )
    )


class EntityIndex:
    """Build a lightweight entity index from the current API response."""

    def __init__(self, matches: Iterable[Match]) -> None:
        self._aliases: dict[str, set[EntityCandidate]] = defaultdict(set)
        for match in matches:
            self._add(match.home_team, "战队", match.game)
            self._add(match.away_team, "战队", match.game)
            self._add(match.league.split(" · ", 1)[0].strip(), "联赛", match.game)

    def _add(self, name: str, kind: str, game: str) -> None:
        if not name or name in {"待定", "TBD", "未标注赛事"}:
            return
        candidate = EntityCandidate(name=name, kind=kind, game=game)
        for alias in _entity_aliases(name):
            self._aliases[alias].add(candidate)

    def resolve(
        self,
        keyword: str,
        static_aliases: Mapping[str, tuple[str, ...]] | None = None,
        games: frozenset[str] = frozenset(),
    ) -> EntityResolution:
        resolved: dict[str, tuple[str, ...]] = {}
        ambiguous: list[EntityCandidate] = []
        corrected: list[str] = []
        static_aliases = static_aliases or {}

        for term in re.split(r"\s+", keyword.strip()):
            if not term:
                continue
            lowered = term.casefold()
            if lowered in static_aliases:
                resolved[lowered] = static_aliases[lowered]
                continue
            candidates = self._aliases.get(normalize_entity(term), set())
            if games:
                candidates = {candidate for candidate in candidates if candidate.game in games}
            if len(candidates) == 1:
                resolved[lowered] = (next(iter(candidates)).name,)
            elif len(candidates) > 1:
                ambiguous.extend(sorted(candidates, key=lambda item: (item.kind, item.name)))
            else:
                fuzzy = self._fuzzy_candidates(normalize_entity(term), games)
                if len(fuzzy) == 1:
                    resolved[lowered] = (fuzzy[0].name,)
                    corrected.append(f"{term} → {fuzzy[0].name}")
                elif len(fuzzy) > 1:
                    ambiguous.extend(fuzzy)

        return EntityResolution(
            aliases=resolved,
            ambiguous=tuple(dict.fromkeys(ambiguous))[:6],
            corrected_terms=tuple(corrected),
        )

    def _fuzzy_candidates(self, key: str, games: frozenset[str]) -> list[EntityCandidate]:
        if len(key) < 3:
            return []
        scored: list[tuple[float, EntityCandidate]] = []
        for alias, candidates in self._aliases.items():
            if abs(len(alias) - len(key)) > max(6, len(key) // 2):
                continue
            score = max(
                SequenceMatcher(None, key, alias).ratio(),
                SequenceMatcher(None, key, alias[: len(key)]).ratio(),
            )
            if score >= 0.78:
                scored.extend(
                    (score, candidate)
                    for candidate in candidates
                    if not games or candidate.game in games
                )
        if not scored:
            return []
        scored.sort(key=lambda item: (-item[0], item[1].name))
        best = scored[0][0]
        return list(
            dict.fromkeys(candidate for score, candidate in scored if best - score <= 0.03)
        )[:4]

    @property
    def teams(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    candidate.name
                    for candidates in self._aliases.values()
                    for candidate in candidates
                    if candidate.kind == "战队"
                },
                key=str.casefold,
            )
        )


def normalize_entity(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", normalized)


def _entity_aliases(name: str) -> set[str]:
    aliases = {normalize_entity(name)}
    words = re.findall(r"[A-Za-z0-9]+", name)
    if len(words) >= 2:
        acronym = "".join(word[0] for word in words if word)
        if len(acronym) >= 2:
            aliases.add(acronym.casefold())
    compact_upper = "".join(char for char in name if char.isupper() or char.isdigit())
    if len(compact_upper) >= 2:
        aliases.add(compact_upper.casefold())
    return {alias for alias in aliases if alias}
