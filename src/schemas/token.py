from typing import Literal

from pydantic import BaseModel, Field


class Token(BaseModel):
    """
    JWT access token response.
    """

    access_token: str
    token_type: Literal["bearer"] = Field(default="bearer")


class TokenPayload(BaseModel):
    """
    Data stored inside the JWT.
    """

    sub: str | None = None