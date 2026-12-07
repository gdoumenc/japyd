import pytest

from japyd import (
    BadRequestError,
    ConflictError,
    JsonApiError,
    JsonApiQueryModel,
    NotFoundError,
    TopLevel,
    UnprocessableEntityError,
)
from japyd.errors import validation_errors
from japyd.jsonapi import http_error_parts, status_phrase
from japyd.media_type import accepted_jsonapi_parameters, check_media_types, parse_media_type, wants_jsonapi

JSONAPI = "application/vnd.api+json"


class TestJsonApiError:
    def test_subclasses(self):
        error = UnprocessableEntityError("wrong")
        assert (error.status, error.title, error.detail) == (422, "Unprocessable Entity", "wrong")
        assert str(error) == "wrong"
        assert NotFoundError().detail.startswith("The requested URL was not found")
        assert ConflictError.status == 409

    def test_not_a_value_error(self):
        # Raised in a pydantic validator, it must not be wrapped in a ValidationError
        assert not issubclass(JsonApiError, ValueError)
        with pytest.raises(UnprocessableEntityError):
            JsonApiQueryModel(filter="wrong(")

    def test_custom_status(self):
        error = JsonApiError("busy", status=429)
        assert (error.status, error.title, error.detail) == (429, "Too Many Requests", "busy")
        assert JsonApiError(status=503).detail

    def test_to_toplevel(self):
        dumped = BadRequestError("wrong", source={"parameter": "sort"}).to_toplevel().model_dump(exclude_none=True)
        assert dumped == {
            "errors": [
                {
                    "id": "400",
                    "status": "400",
                    "title": "Bad Request",
                    "detail": "wrong",
                    "source": {"parameter": "sort"},
                }
            ]
        }

    def test_http_error(self):
        top, status, headers = TopLevel.http_error(NotFoundError("no item"))
        assert status == 404
        assert headers == {"Content-Type": JSONAPI}
        assert top.errors and top.errors[0].detail == "no item"

    def test_http_error_parts(self):
        class WerkzeugLike(Exception):
            code, name, description = 418, "I'm a teapot", "short and stout"

        class StarletteLike(Exception):
            status_code, detail = 404, "missing"

        assert http_error_parts(WerkzeugLike()) == (418, "I'm a teapot", "short and stout")
        assert http_error_parts(StarletteLike()) == (404, "Not Found", "missing")

    def test_status_phrase(self):
        # Stable whatever the Python version, as 3.13 renamed it Unprocessable Content
        assert status_phrase(422) == "Unprocessable Entity"
        assert status_phrase(999) == "Unknown Error"

    def test_validation_errors(self):
        errors = [
            {"loc": ("body", "data", "type"), "msg": "Field required"},
            {"loc": ("query", "pagination", "number"), "msg": "too small"},
            {"loc": ("path", "item_id"), "msg": "not an int"},
            {"loc": ("header", "x-key"), "msg": "missing"},
        ]
        top = validation_errors(errors)
        assert top.errors is not None
        assert [e.source for e in top.errors] == [
            {"pointer": "/data/type"},
            {"parameter": "page[number]"},
            {"parameter": "item_id"},
            {"header": "x-key"},
        ]
        assert {e.status for e in top.errors} == {"400"}

        top = validation_errors([{"loc": ("name",), "msg": "wrong"}], "body")
        assert top.errors and top.errors[0].source == {"pointer": "/name"}


class TestMediaType:
    def test_parse(self):
        assert parse_media_type('Application/Vnd.Api+Json; Profile="a;b"') == (JSONAPI, {"profile": "a;b"})
        assert parse_media_type("text/html") == ("text/html", {})

    def test_accepted(self):
        accept = f'{JSONAPI}; ext="a, b", text/html;q=0.9, {JSONAPI};q=0.5'
        assert accepted_jsonapi_parameters(accept) == [{"ext": "a, b"}, {}]
        assert accepted_jsonapi_parameters(f"{JSONAPI};q=0") == []
        assert accepted_jsonapi_parameters(None) == []

    def test_wants_jsonapi(self):
        assert wants_jsonapi(JSONAPI)
        assert wants_jsonapi(f'{JSONAPI}; profile="p"')
        assert not wants_jsonapi("*/*")
        assert not wants_jsonapi(f'{JSONAPI}; ext="e"')

    def test_check(self):
        check_media_types(JSONAPI, JSONAPI)
        check_media_types(None, None)
        check_media_types("application/json; charset=utf-8", "*/*")
        with pytest.raises(JsonApiError) as e:
            check_media_types(f"{JSONAPI}; charset=utf-8", None)
        assert e.value.status == 415
        with pytest.raises(JsonApiError) as e:
            check_media_types(None, f'{JSONAPI}; ext="e"')
        assert e.value.status == 406


class TestFromQueryParams:
    def test_lists(self):
        query = JsonApiQueryModel.from_query_params(
            [
                ("filter", "equals(a,1)"),
                ("filter", "equals(b,2)"),
                ("include", "c,d"),
                ("sort", "a"),
                ("sort", "b"),
                ("fields[x]", "a,b"),
                ("page[size]", "5"),
                ("unknown", "ignored"),
            ]
        )
        assert [f.attr for f in query.filters] == ["a", "b"]
        assert query.include == {"c", "d"}
        assert query.sort == "a"
        assert query.get_fields("x") == {"a", "b"}
        assert query.pagination.size == 5

    def test_empty(self):
        assert JsonApiQueryModel.from_query_params([]) == JsonApiQueryModel()
