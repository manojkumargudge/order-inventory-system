from typing import Annotated

from fastapi import Query


class Pagination:
    def __init__(
        self,
        page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> None:
        self.offset = (page - 1) * page_size
        self.limit = page_size
