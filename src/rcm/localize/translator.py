"""Machine translation with a memory. Every name is translated once, then read from the database.

A failure never blocks a batch: names that could not be translated simply stay in English and are tried again next time.
Only names of payers, departments, services and categories are sent out; no patient data is ever involved.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.data.name_mapping import normalize_key
from rcm.db.models import NameTranslation
from rcm.localize.glossary import arabic_name
from rcm.logging import get_logger

log = get_logger(__name__)
MAX_CHARS_PER_REQUEST = 4000  # deep_translator's Google backend refuses more than 5000
ORIGIN_GLOSSARY, ORIGIN_MACHINE = "glossary", "machine"


class BatchTranslator(Protocol):
    def translate_many(self, texts: list[str]) -> list[str]: ...


class GoogleBatchTranslator:
    """English to Arabic through deep_translator. Names are sent many per request, one per line; if the answer does not
    have the same number of lines the chunk is split until it does (worst case one name per request)."""

    def __init__(self, target: str = "ar", source: str = "en", backend=None) -> None:
        if backend is None:
            from deep_translator import (
                GoogleTranslator,  # imported here: the package is only needed when translating
            )

            backend = GoogleTranslator(source=source, target=target)
        self._backend = backend

    def translate_many(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        if len(texts) == 1:
            result = self._backend.translate(texts[0])
            if not isinstance(result, str) or not result.strip():
                raise ValueError("empty translation")
            return [result.strip()]
        joined = "\n".join(texts)
        if len(joined) <= MAX_CHARS_PER_REQUEST:
            answer = self._backend.translate(joined)
            lines = [line.strip() for line in answer.split("\n")] if isinstance(answer, str) else []
            if len(lines) == len(texts) and all(lines):
                return lines
        middle = len(texts) // 2
        return self.translate_many(texts[:middle]) + self.translate_many(texts[middle:])


class NameLocalizer:
    """name -> Arabic name. Order: glossary, remembered translations, machine translation (then remembered)."""

    def __init__(
        self, sessions: sessionmaker[Session], translator: BatchTranslator | None, budget_seconds: float = 90.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.sessions = sessions
        self.translator = translator
        self.budget = budget_seconds
        self.clock = clock

    def map(self, names: Iterable[str]) -> dict[str, str]:
        """Arabic for every name that has one; a name that could not be translated is left out (the caller shows it as is)."""
        wanted = {n.strip(): normalize_key(n) for n in names if isinstance(n, str) and n.strip()}
        result: dict[str, str] = {}
        todo: dict[str, str] = {}  # key -> one source spelling
        with self.sessions() as db:
            known = {r.key: r.text for r in db.scalars(select(NameTranslation).where(NameTranslation.key.in_(set(wanted.values()))))}
            for name, key in wanted.items():
                if not key:
                    continue
                if (listed := arabic_name(name)) is not None:
                    result[name] = listed
                elif key in known:
                    result[name] = known[key]
                elif _has_latin(name):
                    todo.setdefault(key, name)
            if todo and self.translator is not None:
                fresh = self._translate(todo)
                for key, text in fresh.items():
                    db.add(NameTranslation(key=key, source=todo[key][:300], text=text[:300], origin=ORIGIN_MACHINE))
                db.commit()
                for name, key in wanted.items():
                    if key in fresh:
                        result[name] = fresh[key]
        return result

    def _translate(self, todo: Mapping[str, str]) -> dict[str, str]:
        assert self.translator is not None
        started = self.clock()
        keys = list(todo)
        done: dict[str, str] = {}
        step = 60  # names per call; the translator splits further when needed
        for start in range(0, len(keys), step):
            if self.clock() - started > self.budget:
                log.warning("translation budget used up: %d names left for next time", len(keys) - start)
                break
            chunk = keys[start:start + step]
            try:
                translated = self.translator.translate_many([todo[k] for k in chunk])
            except Exception as exc:  # network, rate limit, blocked: names stay English and are retried on the next batch
                log.warning("translation failed: %s", type(exc).__name__)
                break
            done.update(dict(zip(chunk, translated, strict=True)))
        return done


def _has_latin(text: str) -> bool:
    return any("a" <= ch.lower() <= "z" for ch in text)
