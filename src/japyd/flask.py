"""Flask integration: pip install 'japyd[flask]'.

Declare the query and body models in a view decorated by flask_pydantic.validate, and return the toplevel.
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
from .errors import JsonApiError, ServerError, validation_errors
from .jsonapi import JSONAPI_CONTENT_TYPE, Error, ResourceTypeError, TopLevel, http_error_parts
from .media_type import check_media_types, wants_jsonapi

__all__ = ["JsonApiApp"]


class JsonApiApp:
    """Flask's extension implementing JSON:API specification."""

    def __init__(self, app: Flask | None = None):
        self.app: Flask | None = None

        if app:
            self.init_app(app)

    def init_app(self, app: Flask):
        """
        - Adds exception handler to transform any exception to TopLevel error.
        - Returns the flask-pydantic validation errors as a 400 error document.
        - Checks the JSON:API media type parameters: 415 on the request content type, 406 on the accept header.
        - Forces response content type to JSON:API.
        """
        self.app = app

        # The validation errors are raised to be returned as a JSON:API error document
        app.config.setdefault("FLASK_PYDANTIC_VALIDATION_ERROR_RAISE", True)

        handle_exception = app.error_handler_spec[None][None].get(Exception)
        app.before_request(self._before_request)
        app.after_request(self._change_content_type)
        app.teardown_request(self._teardown_request)

        def _handle_exception(e: Exception) -> Response:
            status_code: str
            title: str
            detail: str

            if handle_exception:
                try:
                    resp = handle_exception(e)
                    if not isinstance(resp, Response):
                        resp = make_response(resp)
                    status_code = str(resp.status_code)
                    title = str(e)
                    detail = resp.data
                except (HTTPException, JsonApiError) as ex:
                    status, title, detail = http_error_parts(ex)
                    status_code = str(status)
                except (TypeError, AttributeError, ValueError) as ex:
                    status_code = "500"
                    title = type(ex).__name__
                    detail = f"Error in the application exception handler: {ex}"

            elif isinstance(e, FlaskPydanticValidationError):
                return _response(_flask_pydantic_errors(e), HTTPStatus.BAD_REQUEST)
            elif isinstance(e, JsonApiError):
                return _response(e.to_toplevel(), e.status)
            elif isinstance(e, HTTPException):
                status, title, detail = http_error_parts(e)
                status_code = str(status)
            elif isinstance(e, ResourceTypeError):
                # As the JSON:API specification for a type not matching the endpoint
                status_code = "409"
                title = "Conflict"
                detail = str(e)
            else:
                # The handler on Exception prevents Flask from logging the unhandled exception
                app.logger.exception("Exception on %s [%s]", request.path, request.method)
                status_code = "500"
                if app.debug or app.config.get("JSONAPI_EXPOSE_ERRORS", False):
                    title = type(e).__name__
                    detail = str(e)
                else:
                    server_error = ServerError()
                    title = server_error.title
                    detail = server_error.detail

            error = Error(id=status_code, title=title, detail=detail, status=status_code)
            return _response(TopLevel(errors=[error]), int(status_code))

        app.error_handler_spec[None][None][Exception] = _handle_exception

    @staticmethod
    def _before_request() -> None:
        set_query_args(request.args)
        check_media_types(request.headers.get("Content-Type"), request.headers.get("Accept"))

    @staticmethod
    def _teardown_request(_exc: BaseException | None) -> None:
        set_query_args(None)

    def _change_content_type(self, resp: Response) -> Response:
        if wants_jsonapi(request.headers.get("Accept")):
            resp.content_type = JSONAPI_CONTENT_TYPE
        return resp


def _response(toplevel: TopLevel, status: int) -> Response:
    content = toplevel.model_dump_json(exclude_none=True)
    return make_response(content, status, {"Content-Type": JSONAPI_CONTENT_TYPE})


def _flask_pydantic_errors(e: FlaskPydanticValidationError) -> TopLevel:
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
