"""FastAPI integration: pip install 'japyd[fastapi]'.

Call JsonApiApp(app) before declaring the routes, declare the query as `query: JsonApiQuery`, and return the
toplevel or a view result tuple, as with Flask: `query.one(model)`, `query.created(model)`, `query.no_content()`.
"""

from __future__ import annotations

import functools
import inspect
import logging
import typing as t
import warnings
from http import HTTPStatus

try:
    from fastapi import Depends, FastAPI, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse, Response
    from fastapi.routing import APIRoute, APIRouter
    from pydantic import BaseModel, ValidationError
    from starlette.datastructures import MutableHeaders
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from starlette.types import ASGIApp, Message, Receive, Scope, Send
except ImportError as e:  # pragma: no cover
    raise ImportError("The FastAPI integration needs the fastapi extra: pip install 'japyd[fastapi]'") from e

from .context import reset_query_args, set_query_args
from .dotnet import JsonApiQueryModel
from .errors import ConflictError, JsonApiError, ServerError, validation_errors
from .jsonapi import JSONAPI_CONTENT_TYPE, Error, ResourceTypeError, TopLevel, http_error_parts
from .media_type import check_media_types, wants_jsonapi

__all__ = [
    "JsonApiApp",
    "JsonApiMiddleware",
    "JsonApiQuery",
    "JsonApiResponse",
    "JsonApiRoute",
    "JsonApiRouter",
    "jsonapi_query",
    "to_response",
]

logger = logging.getLogger("japyd")


class JsonApiResponse(JSONResponse):
    """JSON response of a pydantic model serialized without the None values, as JSON:API requires."""

    def render(self, content: t.Any) -> bytes:
        if isinstance(content, BaseModel):
            return content.model_dump_json(exclude_none=True).encode("utf-8")
        return super().render(content)


def to_response(result: t.Any, status_code: int = HTTPStatus.OK) -> t.Any:
    """Converts a view result to a response: a model, or a (body, status), (body, headers), (body, status, headers)
    tuple as returned by query.created(), query.no_content() or TopLevel.error(). Any other result is kept.
    """
    if isinstance(result, BaseModel):
        return JsonApiResponse(result, status_code)
    if not isinstance(result, tuple) or len(result) not in (2, 3):
        return result

    body, *rest = result
    headers: dict | None = None
    if isinstance(rest[0], int):
        status_code = rest[0]
        if len(rest) == 2:
            headers = rest[1]
    elif len(rest) == 1 and isinstance(rest[0], dict):
        headers = rest[0]
    else:
        return result

    if body is None or body == "" or body == b"":
        return Response(status_code=status_code, headers=headers)
    if isinstance(body, str | bytes):
        return Response(body, status_code=status_code, headers=headers, media_type="text/plain")
    media_type = headers.get("Content-Type") if headers else None
    return JsonApiResponse(body, status_code, headers, media_type=media_type)


class JsonApiRoute(APIRoute):
    """Route returning the view results as JSON:API responses, serialized as with Flask: exclude_none and tuples.

    The route status code is the default status of a returned model.
    """

    def __init__(self, path: str, endpoint: t.Callable[..., t.Any], **kwargs: t.Any) -> None:
        def status_code() -> int:
            return self.status_code or HTTPStatus.OK

        super().__init__(path, _jsonapi_endpoint(endpoint, status_code), **kwargs)


class JsonApiRouter(APIRouter):
    """APIRouter with JSON:API routes."""

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        kwargs.setdefault("route_class", JsonApiRoute)
        super().__init__(*args, **kwargs)


async def jsonapi_query(request: Request) -> JsonApiQueryModel:
    """Dependency returning the JSON:API query model from the request query parameters."""
    try:
        return JsonApiQueryModel.from_query_params(request.query_params.multi_items())
    except ValidationError as e:
        errors = [{**error, "loc": ("query", *error["loc"])} for error in e.errors(include_url=False)]
        raise RequestValidationError(errors) from e


JsonApiQuery = t.Annotated[JsonApiQueryModel, Depends(jsonapi_query)]


class JsonApiApp:
    """FastAPI extension implementing JSON:API specification.

    - The routes declared after it are JsonApiRoute (use JsonApiRouter for an APIRouter).
    - Converts any exception to a JSON:API error document: validation errors give 400, ResourceTypeError 409.
    - Checks the JSON:API media type parameters: 415 on the request content type, 406 on the accept header.
    - Forces response content type to JSON:API if accepted.

    :param expose_errors: Gives the unhandled exception in the 500 error, by default if the application is in debug.
    """

    def __init__(self, app: FastAPI | None = None, *, expose_errors: bool | None = None):
        self.app: FastAPI | None = None
        self.expose_errors = expose_errors

        if app:
            self.init_app(app)

    def init_app(self, app: FastAPI) -> None:
        self.app = app
        if any(isinstance(r, APIRoute) and not isinstance(r, JsonApiRoute) for r in app.routes):
            msg = "Routes declared before JsonApiApp(app) are not JSON:API routes, call JsonApiApp(app) first"
            warnings.warn(msg, stacklevel=2)
        app.router.route_class = JsonApiRoute

        app.add_exception_handler(JsonApiError, _handle_jsonapi_error)
        app.add_exception_handler(ResourceTypeError, _handle_resource_type_error)
        app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
        app.add_exception_handler(RequestValidationError, _handle_validation_error)

        app.add_middleware(JsonApiMiddleware, expose_errors=lambda: self._expose_errors(app))

    def _expose_errors(self, app: FastAPI) -> bool:
        return app.debug if self.expose_errors is None else self.expose_errors


class JsonApiMiddleware:
    """Checks the media types, sets the JSON:API content type and converts the unhandled exceptions to a 500 error."""

    def __init__(self, app: ASGIApp, expose_errors: t.Callable[[], bool] = lambda: False) -> None:
        self.app = app
        self.expose_errors = expose_errors

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        headers = request.headers
        jsonapi = wants_jsonapi(headers.get("accept"))
        try:
            check_media_types(headers.get("content-type"), headers.get("accept"))
        except JsonApiError as e:
            await _error_response(e.to_toplevel(), e.status)(scope, receive, send)
            return

        started = False

        async def send_jsonapi(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                response_headers = MutableHeaders(scope=message)
                if jsonapi and "content-type" in response_headers:
                    response_headers["content-type"] = JSONAPI_CONTENT_TYPE
            await send(message)

        token = set_query_args(request.query_params)
        try:
            await self.app(scope, receive, send_jsonapi)
        except Exception as e:
            if started or _has_exception_handler(scope):
                raise
            logger.exception("Exception on %s [%s]", request.url.path, request.method)
            if self.expose_errors():
                error = Error(id="500", status="500", title=type(e).__name__, detail=str(e))
                toplevel = TopLevel(errors=[error])
            else:
                toplevel = ServerError().to_toplevel()
            await _error_response(toplevel, HTTPStatus.INTERNAL_SERVER_ERROR)(scope, receive, send)
        finally:
            reset_query_args(token)


def _jsonapi_endpoint(endpoint: t.Callable[..., t.Any], status_code: t.Callable[[], int]) -> t.Callable[..., t.Any]:
    """Wraps the endpoint to convert its result, keeping its signature for the dependency injection."""
    if inspect.iscoroutinefunction(endpoint) or inspect.iscoroutinefunction(getattr(endpoint, "__call__", None)):  # noqa: B004

        @functools.wraps(endpoint)
        async def async_wrapper(*args: t.Any, **kwargs: t.Any) -> t.Any:
            return _convert(await endpoint(*args, **kwargs), status_code(), kwargs)

        return async_wrapper

    @functools.wraps(endpoint)
    def wrapper(*args: t.Any, **kwargs: t.Any) -> t.Any:
        return _convert(endpoint(*args, **kwargs), status_code(), kwargs)

    return wrapper


def _convert(result: t.Any, status_code: int, kwargs: dict[str, t.Any]) -> t.Any:
    """Converts the result, with the status and headers set on a `response: Response` parameter as FastAPI does."""
    if isinstance(result, Response):
        return result
    sub_response = next((v for v in kwargs.values() if isinstance(v, Response)), None)
    response = to_response(result, status_code)
    if sub_response is not None and isinstance(response, Response):
        if sub_response.status_code:
            response.status_code = sub_response.status_code
        response.headers.raw.extend(h for h in sub_response.headers.raw if h[0] != b"content-length")
    return response


def _error_response(toplevel: TopLevel, status: int, headers: t.Mapping[str, str] | None = None) -> JsonApiResponse:
    return JsonApiResponse(toplevel, status, dict(headers or {}), media_type=JSONAPI_CONTENT_TYPE)


def _has_exception_handler(scope: Scope) -> bool:
    """Checks the application has its own handler of unhandled exceptions."""
    app = scope.get("app")
    return Exception in getattr(app, "exception_handlers", {})


async def _handle_jsonapi_error(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, JsonApiError)
    return _error_response(exc.to_toplevel(), exc.status)


async def _handle_resource_type_error(_request: Request, exc: Exception) -> Response:
    # As the JSON:API specification for a type not matching the endpoint
    error = ConflictError(str(exc))
    return _error_response(error.to_toplevel(), error.status)


async def _handle_http_exception(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    status, title, detail = http_error_parts(exc)
    error = Error(id=str(status), status=str(status), title=title, detail=detail)
    if status in (HTTPStatus.NO_CONTENT, HTTPStatus.NOT_MODIFIED):
        return Response(status_code=status, headers=exc.headers)
    return _error_response(TopLevel(errors=[error]), status, exc.headers)


async def _handle_validation_error(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    return _error_response(validation_errors(list(exc.errors())), HTTPStatus.BAD_REQUEST)
