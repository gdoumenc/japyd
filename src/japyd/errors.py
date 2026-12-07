"""Framework independent errors, returned as JSON:API error documents by the Flask and FastAPI integrations.

The errors are not ValueError, so they are not wrapped in a pydantic ValidationError when raised in a validator.
"""

from __future__ import annotations

import typing as t
from http import HTTPStatus

from .jsonapi import Error, TopLevel

# Stable reason phrases, as Python 3.13 renamed 422 to Unprocessable Content
_PHRASES = {HTTPStatus.UNPROCESSABLE_ENTITY.value: "Unprocessable Entity"}

# Locations of the request validation errors, as given first in their 'loc' by FastAPI
_LOCATIONS = ("body", "query", "path", "header", "cookie")


def status_phrase(status: int) -> str:
    """Returns the reason phrase of an HTTP status, used as the error title."""
    try:
        return _PHRASES.get(status) or HTTPStatus(status).phrase
    except ValueError:
        return "Unknown Error"


def http_error_parts(e: t.Any) -> tuple[int, str, str]:
    """Returns the status, title and detail of a JsonApiError, a werkzeug or a Starlette HTTPException.

    The exception is duck typed, so the core does not depend on any framework.
    """
    if isinstance(e, JsonApiError):
        return int(e.status), e.title, e.detail
    if hasattr(e, "code") and hasattr(e, "name"):
        # werkzeug HTTPException
        status = e.code or HTTPStatus.INTERNAL_SERVER_ERROR
        return int(status), str(e.name), str(e.description or e)
    # Starlette HTTPException
    status = getattr(e, "status_code", None) or HTTPStatus.INTERNAL_SERVER_ERROR
    title = status_phrase(status)
    detail = getattr(e, "detail", None)
    return int(status), title, title if detail is None else str(detail)


class JsonApiError(Exception):
    """An error returned as a JSON:API error document with its HTTP status.

    Raise it, or one of its subclasses, anywhere in a view: JsonApiApp converts it to the error document.
    """

    status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    title: str = "Internal Server Error"
    # The default detail
    description: str = "The server encountered an internal error and was unable to complete your request."

    def __init__(
        self,
        detail: str | None = None,
        *,
        status: int | None = None,
        title: str | None = None,
        source: dict | None = None,
    ):
        if status is not None:
            self.status = status
            self.title = title or status_phrase(status)
            self.description = HTTPStatus(status).description
        elif title is not None:
            self.title = title
        self.detail = detail or self.description
        self.source = source
        super().__init__(self.detail)

    def to_error(self) -> Error:
        """Returns the error object of the JSON:API error document."""
        status = str(self.status)
        return Error(id=status, status=status, title=self.title, detail=self.detail, source=self.source)

    def to_toplevel(self) -> TopLevel:
        """Returns the JSON:API error document."""
        return TopLevel(errors=[self.to_error()])


class BadRequestError(JsonApiError):
    """Bad Request (400): a wrong query parameter, an unknown filter attribute or include path."""

    status = HTTPStatus.BAD_REQUEST
    title = "Bad Request"
    description = "The browser (or proxy) sent a request that this server could not understand."


class NotFoundError(JsonApiError):
    """Not Found (404)."""

    status = HTTPStatus.NOT_FOUND
    title = "Not Found"
    description = (
        "The requested URL was not found on the server. If you entered the URL manually please check your spelling "
        "and try again."
    )


class NotAcceptableError(JsonApiError):
    """Not Acceptable (406): the accept header has only unsupported JSON:API media types."""

    status = HTTPStatus.NOT_ACCEPTABLE
    title = "Not Acceptable"
    description = (
        "The resource identified by the request is only capable of generating response entities which have content "
        "characteristics not acceptable according to the accept headers sent in the request."
    )


class ConflictError(JsonApiError):
    """Conflict (409): a resource type not matching the endpoint, or a resource already existing."""

    status = HTTPStatus.CONFLICT
    title = "Conflict"
    description = "A conflict happened while processing the request."


class UnsupportedMediaTypeError(JsonApiError):
    """Unsupported Media Type (415): a JSON:API content type with an unsupported parameter."""

    status = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    title = "Unsupported Media Type"
    description = "The server does not support the media type transmitted in the request."


class UnprocessableEntityError(JsonApiError):
    """Unprocessable Entity (422): a filter or sort syntax error."""

    status = HTTPStatus.UNPROCESSABLE_ENTITY
    title = "Unprocessable Entity"
    description = "The request was well-formed but was unable to be followed due to semantic errors."


class ServerError(JsonApiError):
    """Internal Server Error (500)."""


def validation_errors(errors: list[dict], location: str | None = None) -> TopLevel:
    """Returns the 400 error document of pydantic validation errors.

    :param errors: The pydantic errors, with a location starting by body, query, path, header or cookie if not given.
    :param location: The location of all the errors, if not in their 'loc'.
    """
    status = str(HTTPStatus.BAD_REQUEST.value)
    result = []
    for error in errors:
        loc = [str(part) for part in error.get("loc", ())]
        where = location
        if where is None and loc and loc[0] in _LOCATIONS:
            where, loc = loc[0], loc[1:]
        if where == "body":
            source = {"pointer": "/" + "/".join(loc)}
        elif where == "header":
            source = {"header": loc[0] if loc else ""}
        elif loc:
            source = {"parameter": _query_parameter(loc)}
        else:
            source = None
        result.append(Error(id=status, status=status, title="Bad Request", detail=error.get("msg"), source=source))
    return TopLevel(errors=result)


def _query_parameter(loc: list[str]) -> str:
    """Name of the query parameter, the pagination members being given as page[number] and page[size]."""
    if loc[0] == "pagination" and len(loc) > 1:
        return f"page[{loc[1]}]"
    return loc[0]
