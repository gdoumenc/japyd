import pytest

from japyd import Resource, TopLevel


def test_include(client):
    response = client.get("/orders/3?include=products")
    top = TopLevel.model_validate(response.json)
    assert isinstance(top.data, Resource)
    assert top.data.id == "3"
    assert top.data.attributes["status"] == "open"
    assert top.data.relationships is not None
    assert "products" in top.data.relationships
    assert "products" not in top.data.attributes
    assert "items" not in top.data.relationships
    assert "items" in top.data.attributes
    assert 100.0 in top.data.attributes["items"]
    assert top.included is not None
    assert top.included[0].type == "product"


def test_empty_relationships(client):
    response = client.get("/orders/3")
    data = response.json["data"]
    assert data["relationships"]["customer"] == {"data": None}
    assert data["relationships"]["others"] == {"data": []}
    assert "customer" not in data["attributes"]
    assert "others" not in data["attributes"]


@pytest.mark.parametrize("include", ["products", "customer", "customer.products", "products,customer.products"])
def test_include_valid(client, include):
    response = client.get(f"/orders/3?include={include}")
    assert response.status_code == 200


@pytest.mark.parametrize("include", ["unknown", "items", "status", "customer.unknown", "products.price"])
def test_include_unknown(client, include):
    response = client.get(f"/orders/3?include={include}")
    assert response.status_code == 400
    assert include.split(".")[-1] in response.json["errors"][0]["detail"]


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
