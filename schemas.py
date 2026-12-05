"""Граница доверия: JSON модели проверяется до любых расчётов."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Amount = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Text = Annotated[str, Field(min_length=1, max_length=200)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DayMonth(StrictModel):
    day: Annotated[int, Field(ge=1, le=31)]
    month: Annotated[int, Field(ge=1, le=12)]
    year: Annotated[int, Field(ge=2000, le=2100)] | None = None


class NextVisit(DayMonth):
    time: Annotated[str, Field(pattern=r"^(?:[01]?\d|2[0-3]):[0-5]\d$")] | None = None


class Service(StrictModel):
    name: Text
    price: Amount


class Payment(StrictModel):
    method: Literal["cash", "transfer"]
    amount: Amount


class LearningNote(StrictModel):
    trigger: Annotated[str, Field(min_length=2, max_length=60)]
    rule: Annotated[str, Field(min_length=12, max_length=300)]
    evidence: Annotated[str, Field(min_length=12, max_length=500)]
    kind: Literal["terminology", "format", "lookup_preference"]


class Report(StrictModel):
    client: Text | None
    time: Annotated[str, Field(pattern=r"^(?:[01]?\d|2[0-3]):[0-5]\d$")] | None
    report_date: DayMonth | None
    main_services: Annotated[list[Service], Field(max_length=30)]
    service_description: Text | None = None
    promo: bool
    deposit_used: Amount
    payments: Annotated[list[Payment], Field(max_length=10)]
    membership_visit: bool
    pledge: Amount
    pledge_method: Literal["cash", "transfer"] | None = None
    next_service: Text | None
    next_visit: NextVisit | None
    total: Amount | None
    debt: Amount | None = None
    prepayment_left: Amount | None = None
    membership_purchase: bool = False
    membership_topup: bool = False
    debt_before: Amount | None = None
    membership_type_name: Text | None = None
    membership_total_visits: Annotated[int, Field(ge=1, le=1000)] | None = None
    membership_session: Annotated[int, Field(ge=1, le=1000)] | None = None
    membership_bonus_visits: Annotated[int, Field(ge=0, le=1)] = 0
    membership_price: Amount | None = None
    certificate_used: Amount | None = None
    learning_notes: Annotated[list[LearningNote], Field(max_length=3)] = Field(default_factory=list)
    questions: Annotated[list[Text], Field(max_length=20, description="Уточняющие вопросы косметологу только на русском языке. Если всё понятно — пустой список.")]
