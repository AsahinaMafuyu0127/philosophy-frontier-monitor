"""Reviewed issue evidence. A label month and an actual publication day are distinct facts."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IssueDates:
    labels: frozenset[str]
    days: frozenset[str]
    urls: tuple[str, ...]

    @classmethod
    def collect(cls, facts: Iterable[tuple[str | None, str | None, str]]) -> IssueDates:
        labels, days, urls = set(), set(), {}
        for label, day, url in facts:
            if label:
                labels.add(label)
            if day:
                days.add(day)
            if label or day:
                urls[url] = None
        return cls(frozenset(labels), frozenset(days), tuple(urls))

    @property
    def conflict(self) -> bool:
        return len(self.labels) > 1 or len(self.days) > 1

    @property
    def label(self) -> str | None:
        return next(iter(self.labels)) if len(self.labels) == 1 else None

    @property
    def day(self) -> str | None:
        return next(iter(self.days)) if len(self.days) == 1 else None
