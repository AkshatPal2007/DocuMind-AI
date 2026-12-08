from pydantic import BaseModel, Field, field_validator


class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    deep: bool = False
    k: int = Field(default=6, ge=1, le=20)
    file_name: str | None = Field(default=None, max_length=255)

    @field_validator("query")
    @classmethod
    def validate_query(cls, value):
        return clean_question(value)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    deep: bool = False
    k: int = Field(default=6, ge=1, le=20)
    model: str | None = Field(default=None, max_length=120)
    temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    file_name: str | None = Field(default=None, max_length=255)

    @field_validator("question")
    @classmethod
    def validate_question(cls, value):
        return clean_question(value)


def clean_question(value):
    value = value.strip()
    if not value or "\x00" in value:
        raise ValueError("Enter a valid question.")
    return value
