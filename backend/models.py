from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Mode = Literal["research", "resume", "review", "autonomous"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Input):
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    facts: list[Line] = Field(min_length=1, max_length=100)
    application_fields: dict[str, str] = Field(default_factory=dict, max_length=30)
    verified: bool = False
    allow_cloud: bool = False
    allow_upload: bool = False
    allow_submit: bool = False
    allow_model: bool = False

    @field_validator("application_fields")
    @classmethod
    def fields(cls, values):
        from backend.contact_fields import CONTACT_LABELS
        if any(k not in CONTACT_LABELS.values() or k in {"name","email"} or len(v)>300 for k,v in values.items()):
            raise ValueError("Unsupported profile field")
        return values


class Start(Input):
    url: str = Field(min_length=10, max_length=3000)
    mode: Mode = "review"


class Answer(Input):
    prompt: str = Field(min_length=1, max_length=64)
    answer: str = Field(min_length=1, max_length=2000)


class Action(Input):
    action: Literal["approve", "cancel", "resume", "pause"]
