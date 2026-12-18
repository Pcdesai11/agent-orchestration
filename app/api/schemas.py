from pydantic import BaseModel, Field


class TaskCreate(BaseModel):
    objective: str = Field(min_length=3, max_length=4000)


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    kind: str = "fact"


class MemorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = 5


class EscalationDecision(BaseModel):
    action: str
    note: str = ""
