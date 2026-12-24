"""The shapes of the API's requests and responses."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

Status = Literal[
    "waiting", "in_progress", "waiting_for_sign_off", "decided", "needs_handler"
]
Decision = Literal["approve", "decline", "refer"]
StepKind = Literal["tool_call", "tool_result", "message", "section_read"]
Source = Literal["wording", "manual"]


class SectionRef(BaseModel):
    source: Source
    version: str
    section_id: int
    title: str


class SectionHit(SectionRef):
    excerpt: str


class Evidence(SectionRef):
    text: str

    @property
    def citation(self) -> str:
        return f"Section {self.section_id}. {self.title}"


class Item(BaseModel):
    description: str
    category: str
    amount: float


class Document(BaseModel):
    name: str
    type: str
    content: str


class ClaimSummary(BaseModel):
    claim_id: str
    customer_name: str
    claim_type: str
    summary: str
    amount_claimed: float
    submitted_on: str
    status: Status
    decision: Decision | None
    payout: float | None


class Claim(BaseModel):
    claim_id: str
    policy_id: str
    customer_id: str
    customer_name: str
    claim_type: str
    submitted_on: str
    incident_date: str
    incident_location: str
    summary: str
    story: str
    items: list[Item]
    amount_claimed: float
    documents: list[Document]
    status: Status
    decision: Decision | None
    payout: float | None
    reason: str | None
    policy_section: str | None
    decided_at: str | None
    paid_amount: float | None
    paid_at: str | None
    signed_off_by: str | None
    signed_off_at: str | None
    attention: str | None
    calculation: str | None
    manual_version: str | None


class Trip(BaseModel):
    destination: str
    departs_on: str
    returns_on: str
    trip_cost: float


class Policy(BaseModel):
    policy_id: str
    customer_id: str
    plan: str
    add_ons: list[str]
    purchased_on: str
    sold_through: str
    trip: Trip
    travelers: list[str]
    status: str


class PreviousClaim(BaseModel):
    claim_id: str
    filed_on: str
    incident_date: str
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class Customer(BaseModel):
    """A customer's name and claim history, without their contact details."""

    customer_id: str
    name: str
    customer_since: str
    previous_claims: list[PreviousClaim]


class Handler(BaseModel):
    handler_id: str
    name: str
    role: str
    can_approve_over_limit: bool


class Instructions(BaseModel):
    queue: str
    claim: str


class ClaimWrite(BaseModel):
    attempt_id: str


class NewStep(ClaimWrite):
    kind: Literal["tool_call", "tool_result", "message"]
    text: str


class Step(BaseModel):
    step_id: int
    kind: StepKind
    text: str
    created_at: str
    attempt_id: str | None
    evidence: Evidence | None


class NewDecision(ClaimWrite):
    decision: Decision
    payout: Annotated[float, Field(ge=0)]
    reason: Annotated[str, Field(min_length=1)]
    policy_section: Annotated[str, Field(min_length=1)]
    calculation: str

    @model_validator(mode="after")
    def only_an_approval_pays(self) -> Self:
        if self.decision == "approve" and (
            round(self.payout, 2) <= 0 or not self.calculation.strip()
        ):
            raise ValueError(
                "An approval must have a positive payout and a calculation"
            )
        """Check that a decline or a referral has a payout of 0."""
        if self.decision != "approve" and self.payout != 0:
            raise ValueError("Only an approval has a payout")
        return self


class Payment(ClaimWrite):
    amount: Annotated[float, Field(gt=0)]


class SignOff(BaseModel):
    handler_id: str
