"""The intent: what the user wants, in a domain-free shape the engine, the UI and the executor share."""
from __future__ import annotations
from pydantic import BaseModel, Field


class Answer(BaseModel):
    invitation_id: str
    dimension: str
    value: object
    note: str = ""


class Intent(BaseModel):
    pack: str
    values: dict[str, object] = Field(default_factory=dict)     # dimension id -> answer value
    priorities: list[str] = Field(default_factory=list)          # dimension ids, most important first
    deal_breakers: list[str] = Field(default_factory=list)       # plain-words rules that must hold
    trade_offs: list[str] = Field(default_factory=list)          # plain-words "X over Y unless Z"
    may_do_alone: list[str] = Field(default_factory=list)
    must_ask_first: list[str] = Field(default_factory=list)
    answers: list[Answer] = Field(default_factory=list)
    notes: str = ""

    def apply(self, ans: Answer) -> "Intent":
        self.answers.append(ans)
        self.values[ans.dimension] = ans.value
        return self

    def missing(self, dims: list[str]) -> list[str]:
        return [d for d in dims if d not in self.values]
