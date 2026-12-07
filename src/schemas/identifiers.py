from typing import Annotated

from fastapi import Path

DatabaseId = Annotated[int, Path(gt=0, le=2147483647)]
