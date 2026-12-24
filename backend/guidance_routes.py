"""The bounded documentation lookup API."""

from typing import Annotated

from fastapi import APIRouter, Query

from backend import guidance
from backend.claims import insert_step
from backend.db import Db, transaction
from backend.harness import require_attempt
from backend.models import ClaimWrite, Evidence, SectionHit, SectionRef, Source

router = APIRouter(prefix="/api")


@router.get("/guidance/search", operation_id="search_guidance")
def search_guidance(
    q: Annotated[str, Query(min_length=1, max_length=160)],
) -> list[SectionHit]:
    """Find sections in the wording and claims manual."""
    return guidance.search(q)


@router.get("/guidance/{source}/sections", operation_id="list_sections")
def list_sections(source: Source) -> list[SectionRef]:
    """List section headings for one approved document."""
    return guidance.listing(source)


@router.post(
    "/claims/{claim_id}/guidance/{source}/{section_id}", operation_id="read_section"
)
def read_section(
    claim_id: str, source: Source, section_id: int, request: ClaimWrite, db: Db
) -> Evidence:
    """Read one section and record what the active claim worker opened."""
    with transaction(db):
        require_attempt(db, claim_id, request.attempt_id)
        item = guidance.read(source, section_id)
        insert_step(
            db, (claim_id, request.attempt_id), "section_read", item.citation, item
        )
        return item
