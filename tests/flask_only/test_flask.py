import typing as t
import warnings

import pytest
from flask import Flask
from flask_pydantic import validate

from japyd import JsonApiBaseModel, JsonApiQueryModel, ResourceTypeError
from japyd.flask import JsonApiApp


class Product(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "product"
    id: str
    price: float


class Order(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "order"
    id: str
    products: list[Product]


app = Flask(__name__)
JsonApiApp(app)


def test_without_extension():
    # flask-pydantic alone serializes the toplevel, without the JSON:API errors and content type
    bare = Flask(__name__)

    @bare.get("/orders/<order_id>")
    @validate(exclude_none=True)
    def get_order(order_id: str, query: JsonApiQueryModel):
        return query.one(Order(id=order_id, products=[Product(id="1", price=100.0)]))

    response = bare.test_client().get("/orders/3?include=products", headers={"Accept": "application/vnd.api+json"})
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert response.json["data"]["relationships"] == {"products": {"data": [{"type": "product", "id": "1"}]}}
    assert response.json["included"][0]["type"] == "product"

    assert bare.test_client().get("/unknown").status_code == 404


def test_query_model_outside_a_request():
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
