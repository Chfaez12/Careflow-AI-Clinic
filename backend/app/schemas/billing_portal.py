from decimal import Decimal
from datetime import datetime
from typing import Annotated
from uuid import UUID

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


Code = Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9.-]+$")]


class ClaimCreate(BaseModel):
    # The visit identifies the patient; no separate patient field is needed.
    visit_id: UUID
    billing_type: Literal["self_pay", "insurance"] = "self_pay"
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    # Insurance only:
    payer_name: str | None = Field(default=None, max_length=200)
    diagnosis_codes: list[Code] = Field(default_factory=list, max_length=20)
    procedure_codes: list[Code] = Field(default_factory=list, max_length=30)


class ClaimUpdate(BaseModel):
    # The payer's rejection reason is recorded by the reject action only, never edited here.
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    payer_name: str | None = Field(default=None, max_length=200)
    diagnosis_codes: list[Code] | None = Field(default=None, max_length=20)
    procedure_codes: list[Code] | None = Field(default=None, max_length=30)


class ClaimSubmissionCreate(BaseModel):
    payer_claim_id: str = Field(min_length=1, max_length=100)


class ClaimRejectionCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=5000)


class ClaimAdjudicationCreate(BaseModel):
    payer_paid_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    patient_responsibility: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    adjustment_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    denial_reason: str | None = Field(default=None, max_length=5000)


class ClaimPaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    payment_method: Literal["cash", "card", "bank_transfer", "mobile_wallet", "other"]
    reference: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    received_at: datetime | None = None


class ClaimPaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    received_by_staff_id: UUID | None
    amount: Decimal
    payment_method: str
    reference: str | None
    notes: str | None
    received_at: datetime
    created_at: datetime


class ClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clinic_id: UUID
    patient_id: UUID
    visit_id: UUID | None
    billing_type: str = "insurance"
    payer_name: str | None
    payer_claim_id: str | None
    status: str
    diagnosis_codes: list
    procedure_codes: list
    amount: Decimal | None
    payer_paid_amount: Decimal = Decimal("0")
    patient_responsibility: Decimal = Decimal("0")
    adjustment_amount: Decimal = Decimal("0")
    denial_reason: str | None = None
    rejection_reason: str | None
    submitted_at: datetime | None
    adjudicated_at: datetime | None = None
    created_at: datetime


class ClaimListItem(ClaimRead):
    patient_name: str


class ClaimDetailRead(ClaimRead):
    patient_name: str
    patient_paid_amount: Decimal = Decimal("0")
    patient_balance: Decimal = Decimal("0")
    payments: list[ClaimPaymentRead] = Field(default_factory=list)


class ClaimList(BaseModel):
    items: list[ClaimListItem]
    limit: int
    offset: int
    has_more: bool
