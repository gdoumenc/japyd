"""Query parameters of the current request, set by the Flask and FastAPI integrations."""

from __future__ import annotations

import typing as t
from contextvars import ContextVar, Token

_query_args: ContextVar[t.Mapping[str, t.Any] | None] = ContextVar("japyd_query_args", default=None)


def get_query_args() -> t.Mapping[str, t.Any] | None:
    """Returns the query parameters of the current request, None outside a request handled by JsonApiApp."""
    return _query_args.get()


def set_query_args(args: t.Mapping[str, t.Any] | None) -> Token:
    return _query_args.set(args)


def reset_query_args(token: Token) -> None:
    _query_args.reset(token)
