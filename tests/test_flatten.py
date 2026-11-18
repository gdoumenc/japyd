import json
import typing as t
from pathlib import Path

import pytest
from flask import Flask
from flask_pydantic import validate

from japyd import (
    JsonApiApp,
    JsonApiBaseModel,
    JsonApiQueryModel,
    Resource,
    TopLevel,
    extract_relationship,
    flatten_resource,
)

BODY = json.loads((Path(__file__).parent / "_flatten_data.json").read_text())


class TestFlatten:

    def test_flatten(self):
        toplevel = TopLevel.model_validate(BODY)
        assert toplevel is not None
        assert isinstance(toplevel.data, Resource)

        data = flatten_resource(toplevel.data)
        assert data is not None
        assert isinstance(data, dict)
        assert data["type"] == "eshop.order.billing_element"
        assert data["id"] == "ID"
        assert data["supplier"] == "supplier"

        order_data = extract_relationship(toplevel, "order")
        assert order_data is not None
        assert isinstance(order_data, Resource)
        assert order_data.type == "eshop.order.order"
        assert order_data.id == "916"
        assert order_data.attributes["created"] == "2026-04-10T09:09:15.567734Z"

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order")
        assert data is not None
        assert isinstance(data, dict)
        assert data["type"] == "eshop.order.billing_element"
        assert "order" in data
        assert data["order"]["id"] == "916"
        assert data["order"]["created"] == "2026-04-10T09:09:15.567734Z"

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order|tenant")
        assert data is not None
        assert isinstance(data, dict)
        assert "order" in data
        assert data["order"]["id"] == "916"
        assert "tenant" in data
        assert data["tenant"]["id"] == "tenant"

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order.frozen_login")
        assert "order" in data
        assert "frozen_login" in data["order"]
        assert data["order"]["frozen_login"]["type"] == "eshop.user.login"
        assert data["order"]["frozen_login"]["id"] == "1058"
        assert data["order"]["frozen_login"]["email"] == "test@test.fr"

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order.lines")
        assert "lines" in data["order"]
        lines = data["order"]["lines"]
        assert isinstance(lines, list)
        assert len(lines) == 2
        line1 = lines[0]
        assert isinstance(line1, dict)
        assert line1["type"] == "eshop.order.line"
        assert line1["id"] == "3817"
        assert line1["quantity"] == 1

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order.lines.product")
        assert "lines" in data["order"]
        lines = data["order"]["lines"]
        line1 = lines[0]
        assert "product" in line1
        product1 = line1["product"]
        assert isinstance(product1, dict)
        assert product1["type"] == "eshop.catalog.product"
        assert product1["id"] == "3970"
        assert product1["reference"] == "Produit livré"
        line2 = lines[1]
        assert "product" in line2
        product2 = line2["product"]
        assert isinstance(product2, dict)
        assert product2["id"] == "3969"
        assert product2["reference"] == "PRODUIT123"

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="order.lines.product|product_page")
        assert "lines" in data["order"]
        lines = data["order"]["lines"]
        line1 = lines[0]
        assert "product" in line1
        product1 = line1["product"]
        assert isinstance(product1, dict)
        assert product1["reference"] == "Produit livré"
        page1 = line1["product_page"]
        assert isinstance(page1, dict)
        assert page1["slug"] == "mon_produit"
        line2 = lines[1]
        assert "product" in line2
        product2 = line2["product"]
        assert isinstance(product2, dict)
        assert product2["reference"] == "PRODUIT123"
        page2 = line2["product_page"]
        assert isinstance(page2, dict)
        assert page2["slug"] == "autre_produit"

        data = flatten_resource(
            toplevel.data, toplevel=toplevel, pattern="order|tenant,order.lines.product|product_page"
        )
        assert data is not None
        assert isinstance(data, dict)
        assert "order" in data
        assert data["order"]["id"] == "916"
        assert data["order"]["lines"][0]["id"] == "3817"
        assert data["order"]["lines"][0]["product"]["id"] == "3970"
        assert data["order"]["lines"][1]["product_page"]["slug"] == "autre_produit"
        assert "tenant" in data
        assert data["tenant"]["id"] == "tenant"

    def test_flatten_attr_not_found(self):
        toplevel = TopLevel.model_validate(BODY)
        
        # Test that flattening a non-existent attribute raises AttributeError
        with pytest.raises(AttributeError) as exc_info:
            flatten_resource(toplevel.data, toplevel=toplevel, pattern="nonexistent")
        assert "Relationship nonexistent not found in resource" in str(exc_info.value)
        
        # Test that flattening a non-existent attribute with ? suffix does not raise error
        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="nonexistent?")
        assert data is not None
        assert isinstance(data, dict)
        assert "nonexistent" not in data

    def test_flatten_optional_without_relationships(self):
        # The billing resource has no relationships at all (e.g. restricted by fields[...])
        body = {
            "data": {
                "type": "order",
                "id": "1",
                "attributes": {},
                "relationships": {"billing": {"data": {"type": "billing", "id": "2"}}},
            },
            "included": [{"type": "billing", "id": "2", "attributes": {"email": "a@b.c"}}],
        }
        toplevel = TopLevel.model_validate(body)
        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="billing.default_billing?")
        assert data["billing"]["email"] == "a@b.c"
        assert "default_billing" not in data["billing"]

        data = flatten_resource(toplevel.data, toplevel=toplevel, pattern="billing.default_billing?|other?")
        assert data["billing"]["email"] == "a@b.c"

        with pytest.raises(AttributeError) as exc_info:
            flatten_resource(toplevel.data, toplevel=toplevel, pattern="billing.default_billing")
        assert "Relationship default_billing not found in resource" in str(exc_info.value)


class Author(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "author"

    id: str
    name: str


class Book(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "book"

    id: str
    title: str
    author: Author


app = Flask(__name__)
JsonApiApp(app)


@app.get("/books/<book_id>")
@validate(exclude_none=True)
def get_book(book_id: str, query: JsonApiQueryModel):
    return query.one(Book(id=book_id, title="Dune", author=Author(id="2", name="Frank Herbert")))


@pytest.fixture()
def client():
    return app.test_client()


class TestFlattenParameter:

    def test_flatten_paths(self, client, recwarn):
        response = client.get("/books/3?flattenPaths=author")
        assert response.status_code == 200
        data = response.json["data"]
        assert data["attributes"]["author"] == {"type": "author", "id": "2", "name": "Frank Herbert"}
        assert "relationships" not in data
        assert not [w for w in recwarn if issubclass(w.category, DeprecationWarning)]

    def test_deprecated_flatten(self, client):
        with pytest.warns(DeprecationWarning, match="use flattenPaths instead"):
            response = client.get("/books/3?flatten=author")
        assert response.status_code == 200
        assert response.json["data"]["attributes"]["author"]["name"] == "Frank Herbert"

    def test_both_flatten_parameters(self, client):
        response = client.get("/books/3?flatten=author&flattenPaths=author")
        assert response.status_code == 400
        assert "use only flattenPaths" in response.json["errors"][0]["detail"]

    def test_python_constructor(self, recwarn):
        # The flatten attribute name is kept in Python, without deprecation
        assert JsonApiQueryModel(flatten="author").flatten == "author"
        assert JsonApiQueryModel.model_validate({"flattenPaths": "author"}).flatten == "author"
        assert not [w for w in recwarn if issubclass(w.category, DeprecationWarning)]
