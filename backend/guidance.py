"""Search the two approved claims documents by numbered Markdown section."""

import re
import sqlite3
from functools import lru_cache

from fastapi import HTTPException

from backend.models import Evidence, NewDecision, SectionHit, SectionRef, Source
from backend.seed import DATA

SOURCES: dict[Source, str] = {
    "wording": "policy_wording.md",
    "manual": "claims_manual.md",
}
HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
VERSION = re.compile(r"^Version (\d+(?:\.\d+)*)", re.MULTILINE)
WORDS = re.compile(r"[\w-]+")
RESULT_LIMIT = 6
EXCERPT_LENGTH = 180


@lru_cache(maxsize=len(SOURCES))
def sections(source: Source) -> tuple[Evidence, ...]:
    """Index headings, keeping nested detail with its parent section."""
    text = (DATA / SOURCES[source]).read_text(encoding="utf-8")
    version = VERSION.search(text)
    if version is None:
        raise ValueError(f"No version header in {source}")
    headings = list(HEADING.finditer(text))
    ends = [heading.start() for heading in headings[1:]] + [len(text)]
    return tuple(
        Evidence(
            source=source,
            version=version.group(1),
            section_id=int(heading.group(1)),
            title=heading.group(2),
            text=text[heading.end() : end].strip(),
        )
        for heading, end in zip(headings, ends, strict=True)
    )


def listing(source: Source) -> list[SectionRef]:
    """List headings without their full text."""
    return [
        SectionRef.model_validate(item.model_dump(exclude={"text"}))
        for item in sections(source)
    ]


def read(source: Source, section_id: int) -> Evidence:
    """Retrieve one known section rather than a whole file."""
    for item in sections(source):
        if item.section_id == section_id:
            return item
    raise HTTPException(404, "Guidance section not found")


def excerpt(text: str, terms: set[str]) -> str:
    """Show a short preview near the first matching word."""
    body = " ".join(text.split())
    first = next(
        (
            word.start()
            for word in WORDS.finditer(body)
            if word.group().casefold() in terms
        ),
        0,
    )
    start = max(0, first - 30)
    end = start + EXCERPT_LENGTH
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


def search(query: str) -> list[SectionHit]:
    """Rank section titles and text by overlap with the query."""
    phrase = " ".join(query.casefold().split())
    terms = set(WORDS.findall(phrase))
    if not terms:
        return []
    matches: list[tuple[int, Evidence]] = []
    for source in SOURCES:
        for item in sections(source):
            title, body = item.title.casefold(), item.text.casefold()
            score = 5 * len(terms & set(WORDS.findall(title))) + len(
                terms & set(WORDS.findall(body))
            )
            score += 8 * (phrase in title or phrase in body)
            if score:
                matches.append((score, item))
    matches.sort(key=lambda match: match[0], reverse=True)
    return [
        SectionHit.model_validate(
            dict(item.model_dump(exclude={"text"}), excerpt=excerpt(item.text, terms))
        )
        for _, item in matches[:RESULT_LIMIT]
    ]


def decision_evidence(db: sqlite3.Connection, decision: NewDecision) -> str:
    """Require a real wording citation and a manual read on this attempt."""
    rows = db.execute(
        "SELECT evidence FROM steps WHERE attempt_id = ? AND evidence IS NOT NULL",
        (decision.attempt_id,),
    )
    opened = [Evidence.model_validate_json(row["evidence"]) for row in rows]
    manual = next((item for item in opened if item.source == "manual"), None)
    wording = any(
        item.source == "wording" and item.citation == decision.policy_section.strip()
        for item in opened
    )
    if manual is None or not wording:
        raise HTTPException(
            422, "Open both sources and cite a wording section you read"
        )
    return manual.version
