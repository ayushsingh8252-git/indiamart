import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Category = Literal[
    "chemicals",
    "engineering",
    "textiles",
    "machinery",
    "electrical",
    "plastics",
    "packaging",
    "food",
    "construction",
    "pharma",
    "other",
]
State = Literal[
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chandigarh",
    "Chhattisgarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Lakshadweep",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
]


def indian_mobile(value: str) -> str:
    """Accepts the usual ways of writing an Indian mobile number; returns +91XXXXXXXXXX."""
    match = re.fullmatch(r"(?:\+?91|0)?([6-9]\d{9})", re.sub(r"[\s().-]", "", value), re.ASCII)
    if not match:
        raise ValueError("not an Indian mobile number")
    return f"+91{match[1]}"


Email = Annotated[EmailStr, AfterValidator(str.lower)]
Mobile = Annotated[str, AfterValidator(indian_mobile)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class SignupIn(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)
    company_name: Line
    phone: Mobile
    category: Category = "other"  # asked later, with the products


class LoginIn(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class MagicLinkIn(BaseModel):
    email: Email


class VerifyIn(BaseModel):
    token: str = Field(max_length=100)


class WhatsAppIn(BaseModel):
    wa_number: Mobile


class WhatsAppAccountIn(BaseModel):
    # Digits only: these become part of a web address
    wa_phone_id: str = Field(pattern=r"^[0-9]{5,30}$")
    wa_waba_id: str = Field(pattern=r"^[0-9]{5,30}$")
    wa_token: str = Field(pattern=r"^[A-Za-z0-9._|-]{10,1000}$")


class WhatsAppSignupIn(BaseModel):
    """What Meta's window hands to the page. Digits only, as above."""

    code: str = Field(min_length=1, max_length=4000)
    phone_id: str = Field(pattern=r"^[0-9]{5,30}$")
    waba_ids: list[Annotated[str, Field(pattern=r"^[0-9]{5,30}$")]] = Field(
        min_length=1, max_length=5
    )


class CatalogueIn(BaseModel):
    catalogue_text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)
    ]
    delivery_states: list[State] = Field(default=[], max_length=36)
    min_order_value: int | None = Field(default=None, ge=0, le=1_000_000_000)
    category: Category | None = None


class SellerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    email: str
    company_name: str
    category: str
    plan: str
    onboarding_step: str
    wa_number: str | None
    catalogue_text: str | None
    delivery_states: list[str]
    min_order_value: int | None
