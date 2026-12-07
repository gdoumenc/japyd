"""Flask integration: pip install 'japyd[flask]'.

Register the extension with JsonApiApp(app), declare the query and body models in views decorated by
flask_pydantic.validate(exclude_none=True), and return the documents built by the query.
"""

from __future__ import annotations

from http import HTTPStatus

try:
    from flask import Flask, Response, make_response, request
    from flask_pydantic.exceptions import ValidationError as FlaskPydanticValidationError  # type: ignore[import-untyped]
    from werkzeug.exceptions import HTTPException
except ImportError as e:  # pragma: no cover
    raise ImportError("The Flask integration needs the flask extra: pip install 'japyd[flask]'") from e

from .context import set_query_args
from .errors import ConflictError, JsonApiError, ServerError, http_error_parts, validation_errors
from .jsonapi import JSONAPI_CONTENT_TYPE, Error, ResourceTypeError, TopLevel
from .media_type import check_media_types, wants_jsonapi

__all__ = ["JsonApiApp"]


class JsonApiApp:
    """Flask extension implementing the JSON:API specification.

    - Converts any exception to a JSON:API error document: validation errors give 400, ResourceTypeError 409.
    - Checks the JSON:API media type parameters: 415 on the request content type, 406 on the accept header.
    - Sets the JSON:API content type on the responses if the client accepts it.

    An unhandled exception is logged and hidden behind a generic 500, unless the application is in debug mode or the
    JSONAPI_EXPOSE_ERRORS configuration is set.
    """

    def __init__(self, app: Flask | None = None):
        self.app: Flask | None = None

        if app:
            self.init_app(app)

    def init_app(self, app: Flask) -> None:
        """Registers the request hooks and the exception handler.

        An exception handler already registered on Exception is still called, its response being wrapped in an error
        document.
        """
        self.app = app

        # The validation errors are raised to be returned as a JSON:API error document
        app.config.setdefault("FLASK_PYDANTIC_VALIDATION_ERROR_RAISE", True)

        handle_exception = app.error_handler_spec[None][None].get(Exception)
        app.before_request(self._before_request)
        app.after_request(self._change_content_type)
        app.teardown_request(self._teardown_request)

        def _handle_exception(e: Exception) -> Response:
            if handle_exception:
                error = _application_error(handle_exception, e)
            elif isinstance(e, FlaskPydanticValidationError):
                return _response(_flask_pydantic_errors(e), HTTPStatus.BAD_REQUEST)
            elif isinstance(e, JsonApiError):
                error = e
            elif isinstance(e, HTTPException):
                status, title, detail = http_error_parts(e)
                error = JsonApiError(detail, status=status, title=title)
            elif isinstance(e, ResourceTypeError):
                # As the JSON:API specification for a type not matching the endpoint
                error = ConflictError(str(e))
            else:
                # The handler on Exception prevents Flask from logging the unhandled exception
                app.logger.exception("Exception on %s [%s]", request.path, request.method)
                expose = app.debug or app.config.get("JSONAPI_EXPOSE_ERRORS", False)
                error = ServerError(str(e), title=type(e).__name__) if expose else ServerError()
            return _response(error.to_toplevel(), error.status)

        app.error_handler_spec[None][None][Exception] = _handle_exception

    @staticmethod
    def _before_request() -> None:
        # The query parameters for a query model built in the view
        set_query_args(request.args)
        check_media_types(request.headers.get("Content-Type"), request.headers.get("Accept"))

    @staticmethod
    def _teardown_request(_exc: BaseException | None) -> None:
        set_query_args(None)

    def _change_content_type(self, resp: Response) -> Response:
        if wants_jsonapi(request.headers.get("Accept")):
            resp.content_type = JSONAPI_CONTENT_TYPE
        return resp


def _application_error(handle_exception, e: Exception) -> JsonApiError:
    """Returns the error of the application exception handler: its response, or the HTTP error it raises."""
    try:
        resp = handle_exception(e)
        if not isinstance(resp, Response):
            resp = make_response(resp)
        return JsonApiError(resp.get_data(as_text=True), status=resp.status_code, title=str(e))
    except (HTTPException, JsonApiError) as ex:
        status, title, detail = http_error_parts(ex)
        return JsonApiError(detail, status=status, title=title)
    except (TypeError, AttributeError, ValueError) as ex:
        return ServerError(f"Error in the application exception handler: {ex}", title=type(ex).__name__)


def _response(toplevel: TopLevel, status: int) -> Response:
    """Returns the error document response."""
    content = toplevel.model_dump_json(exclude_none=True)
    return make_response(content, status, {"Content-Type": JSONAPI_CONTENT_TYPE})


def _flask_pydantic_errors(e: FlaskPydanticValidationError) -> TopLevel:
    """Returns the 400 error document of the flask-pydantic validation errors, one error per invalid value."""
    errors: list[Error] = []
    for location, params in (
        ("path", e.path_params),
        ("query", e.query_params),
        ("body", e.body_params),
        ("body", e.form_params),
    ):
        if params:
            errors += validation_errors(params, location).errors or []
    return TopLevel(errors=errors)
