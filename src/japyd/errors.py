"""Framework independent errors, returned as JSON:API error documents by the Flask and FastAPI integrations.

The errors are not ValueError, so they are not wrapped in a pydantic ValidationError when raised in a validator.
"""

from __future__ import annotations

from http import HTTPStatus

from .jsonapi import Error, TopLevel, status_phrase


class JsonApiError(Exception):
    """An error returned as a JSON:API error document with its HTTP status.

    Raise it, or one of its subclasses, anywhere in a view: JsonApiApp converts it to the error document.
    """

    status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    title: str = "Internal Server Error"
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
        status = str(self.status)
        return Error(id=status, status=status, title=self.title, detail=self.detail, source=self.source)

    def to_toplevel(self) -> TopLevel:
        return TopLevel(errors=[self.to_error()])


class BadRequestError(JsonApiError):
    status = HTTPStatus.BAD_REQUEST
    title = "Bad Request"
    description = "The browser (or proxy) sent a request that this server could not understand."


class NotFoundError(JsonApiError):
    status = HTTPStatus.NOT_FOUND
    title = "Not Found"
    description = (
        "The requested URL was not found on the server. If you entered the URL manually please check your spelling "
        "and try again."
    )


class NotAcceptableError(JsonApiError):
    status = HTTPStatus.NOT_ACCEPTABLE
    title = "Not Acceptable"
    description = (
        "The resource identified by the request is only capable of generating response entities which have content "
        "characteristics not acceptable according to the accept headers sent in the request."
    )


class ConflictError(JsonApiError):
    status = HTTPStatus.CONFLICT
    title = "Conflict"
    description = "A conflict happened while processing the request."


class UnsupportedMediaTypeError(JsonApiError):
    status = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    title = "Unsupported Media Type"
    description = "The server does not support the media type transmitted in the request."


class UnprocessableEntityError(JsonApiError):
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
        if where is None and loc and loc[0] in ("body", "query", "path", "header", "cookie"):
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
