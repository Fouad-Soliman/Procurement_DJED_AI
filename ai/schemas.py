"""The shapes a model must answer in. Every field is required, so "unknown" is an explicit null.

None of these lets a model choose a request's route, except LlmOnly, which exists
to measure what happens without the engine.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict

Category = Literal["services", "office_supplies", "it_hardware", "software", "spare_parts"]
Site = Literal["Cairo Head Office", "Alexandria Depot"]
Approver = Literal["Line Manager", "Department Head", "Finance Director", "Chief Financial Officer",
                   "Information Security", "Depot Manager"]


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftRule(Shape):
    clause: str
    kind: Literal["base_route", "additional_step", "exception_authority", "restart_on_increase", "replacement_route"]
    amount_gt: int | None
    amount_lte: int | None
    site: Site | None
    category: Category | None
    urgent: bool | None
    route: list[str] | None
    add_first: str | None
    replaces: str | None
    quote: str


class SkippedClause(Shape):
    clause: str
    why: str


class DraftRules(Shape):
    rules: list[DraftRule]
    skipped: list[SkippedClause]


class SiteFact(Shape):
    value: Site | None
    quote: str | None


class CategoryFact(Shape):
    value: Category | None
    quote: str | None


class UrgentFact(Shape):
    value: bool | None
    quote: str | None


class TextFact(Shape):
    value: str | None
    quote: str | None


class AmountFact(Shape):
    value: int | None
    quote: str | None


class RequestFacts(Shape):
    site: SiteFact
    category: CategoryFact
    urgent: UrgentFact
    currency: TextFact
    amount: AmountFact
    submitted: TextFact


class Amendment(Shape):
    reason: str
    label: Literal["material", "not_material", "unclear"]
    quote: str


class MemoPoint(Shape):
    side: Literal["for", "against"]
    doc_id: str
    quote: str
    why: str


class MemoEvidence(Shape):
    points: list[MemoPoint]


class Point(Shape):
    text: str
    clauses: list[str]


class Explanation(Shape):
    summary: str
    points: list[Point]


class ChallengeAnswer(Shape):
    answerable: bool
    answer: str
    clauses: list[str]


class LlmOnlyAnswer(Shape):
    request_id: str
    working: str
    status: Literal["decided", "disputed", "insufficient_information"]
    route: list[Approver] | None


class LlmOnly(Shape):
    answers: list[LlmOnlyAnswer]
