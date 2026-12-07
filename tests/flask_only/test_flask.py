import warnings

import pytest
from flask import Flask
from flask_pydantic import validate

from japyd import JsonApiQueryModel, ResourceTypeError
from japyd.flask import JsonApiApp

app = Flask(__name__)
JsonApiApp(app)


@app.route("/error")
@validate(exclude_none=True)
def get_error():
    return "error", 405


@app.route("/pagination")
@validate(exclude_none=True)
def get_pagination():
    # Built manually in the view, the query model gets the pagination from the request
    return {"size": JsonApiQueryModel().pagination.size}


@pytest.fixture()
def client():
    return app.test_client()


def test_plain_view_result_kept(client):
    response = client.get("/error")
    assert response.status_code == 405
    assert "application/vnd.api+json" not in response.headers["Content-Type"]
    assert response.text == "error"


def test_pagination_from_request(client):
    assert client.get("/pagination?page[size]=5").json == {"size": 5}
    assert JsonApiQueryModel().pagination.size == 20


def test_validation_error_raise_config():
    assert app.config["FLASK_PYDANTIC_VALIDATION_ERROR_RAISE"] is True

    other = Flask(__name__)
    other.config["FLASK_PYDANTIC_VALIDATION_ERROR_RAISE"] = False
    JsonApiApp(other)
    assert other.config["FLASK_PYDANTIC_VALIDATION_ERROR_RAISE"] is False


def test_resource_type_error_is_a_value_error():
    assert issubclass(ResourceTypeError, ValueError)


def test_deprecated_root_import():
    with pytest.warns(DeprecationWarning, match="japyd.flask"):
        from japyd import JsonApiApp as RootJsonApiApp
    assert RootJsonApiApp is JsonApiApp

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        from japyd.flask import JsonApiApp as _  # noqa: F401
