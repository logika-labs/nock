"""What nock stands in for on Pythons older than its newest features: each
reads the same on every Python the suite runs on."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Literal, Optional, TypedDict

from nock.commands import Option, get_args, get_origin, schema_of, type_hints
from nock.compat import (
    Annotated,
    NotRequired,
    StrEnum,
    is_relative_to,
    removeprefix,
    removesuffix,
    tomllib,
)
from nock.utils import parse_moment


class Shade(StrEnum):
    DARK = "dark"


class Query(TypedDict):
    words: list[str]
    limit: NotRequired[int | None]


def declared(
    names: list[str] | None,
    mode: Literal["a", "b"],
    pairs: dict[str, tuple[int, ...]],
    *,
    source: Annotated[str | None, Option("--from", help="Where from.")] = None,
) -> None: ...


def test_a_str_enum_prints_and_formats_as_its_value() -> None:
    assert str(Shade.DARK) == f"{Shade.DARK}" == "dark"
    assert Shade("dark") is Shade.DARK and Shade.DARK == "dark"


def test_hints_in_newer_syntax_read_as_typing_s_forms() -> None:
    hints = type_hints(declared)
    assert get_args(hints["names"])[1] is type(None)
    assert get_origin(get_args(hints["names"])[0]) is list
    assert hints["mode"] == Literal["a", "b"]
    assert get_origin(hints["pairs"]) is dict
    assert get_origin(hints["source"]) is Annotated
    inner, option = get_args(hints["source"])
    assert inner == Optional[str] and option.flags == ("--from",)
    assert hints["return"] is type(None)


def test_a_typed_dict_s_not_required_keys_are_optional_in_its_schema() -> None:
    schema = schema_of(Query)
    assert schema["required"] == ["words"]
    assert schema["properties"]["limit"] == {"anyOf": [{"type": "integer"}, {"type": "null"}]}


def test_toml_string_and_path_helpers() -> None:
    assert tomllib.loads('a = [1, "x"]\n[b]\nc = true\n') == {"a": [1, "x"], "b": {"c": True}}
    assert removeprefix("unread x", "unread ") == "x" and removeprefix("x", "") == "x"
    assert removesuffix("name.git", ".git") == "name" and removesuffix("x", "") == "x"
    assert is_relative_to(PurePosixPath("/a/b"), PurePosixPath("/a"))
    assert not is_relative_to(PurePosixPath("/ab"), PurePosixPath("/a"))


def test_a_moment_with_any_fraction_of_a_second_is_read() -> None:
    nine = parse_moment("2026-11-02T10:00:00.123456789+02:00")
    assert nine == datetime(2026, 11, 2, 10, 0, 0, 123456, timezone(timedelta(hours=2)))
    assert parse_moment("2026-11-02T10:00:00.1Z") == datetime(
        2026, 11, 2, 10, 0, 0, 100000, timezone.utc
    )
