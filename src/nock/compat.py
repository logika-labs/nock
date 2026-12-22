"""What newer Pythons have and nock runs without, down to Python 3.8: TOML
(`tomllib`, else the vendored tomli), `StrEnum`, the typing forms commands
are declared with (`nock.commands` reads them), and a few string and path
methods."""

from __future__ import annotations

import enum
import sys
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    from nock.vendor import tomli as tomllib

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:

    class StrEnum(str, enum.Enum):
        """A string-valued enum that prints as its value, as 3.11's does."""

        def __str__(self) -> str:
            return str(self.value)


if TYPE_CHECKING:
    from typing_extensions import (  # pyright: ignore[reportMissingModuleSource]
        Annotated,
        NotRequired,
        Required,
    )
else:
    if sys.version_info >= (3, 11):
        from typing import NotRequired, Required
    if sys.version_info >= (3, 9):
        from typing import Annotated

__all__ = [
    "Annotated",
    "NotRequired",
    "Required",
    "StrEnum",
    "Subscripted",
    "is_relative_to",
    "removeprefix",
    "removesuffix",
    "tomllib",
]


class Form:
    """`Annotated`, `NotRequired` or `Required` on a Python without it."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __getitem__(self, arguments: Any) -> Subscripted:
        return Subscripted(self, arguments if isinstance(arguments, tuple) else (arguments,))

    def __repr__(self) -> str:
        return f"nock.compat.{self.name}"


class Subscripted:
    """A `Form` with its arguments: `Annotated[int, Option()]`."""

    def __init__(self, form: Form, arguments: tuple[Any, ...]) -> None:
        self.form = form
        self.arguments = arguments

    def __repr__(self) -> str:
        return f"{self.form!r}[{', '.join(map(repr, self.arguments))}]"


if not TYPE_CHECKING:
    if sys.version_info < (3, 9):
        Annotated = Form("Annotated")
    if sys.version_info < (3, 11):
        NotRequired = Form("NotRequired")
        Required = Form("Required")


def removeprefix(text: str, prefix: str) -> str:
    """`str.removeprefix` (3.9)."""
    return text[len(prefix) :] if prefix and text.startswith(prefix) else text


def removesuffix(text: str, suffix: str) -> str:
    """`str.removesuffix` (3.9)."""
    return text[: -len(suffix)] if suffix and text.endswith(suffix) else text


def is_relative_to(path: PurePath, other: PurePath) -> bool:
    """`PurePath.is_relative_to` (3.9)."""
    try:
        path.relative_to(other)
    except ValueError:
        return False
    return True
