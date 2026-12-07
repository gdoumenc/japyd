from japyd import TopLevel


def test_one(client):
    response = client.get("/items/1")
    assert response.status_code == 200
    data = {"type": "item", "id": "1", "attributes": {"name": "d", "rank": 1}}
    assert response.json == {"data": data, "meta": {"count": 1}}


def test_one_or_none(client):
    response = client.get("/items/unknown/or_none")
    assert response.status_code == 200
    assert response.json == {"data": None, "meta": {"count": 0}}


def test_no_content(client):
    response = client.delete("/items/1")
    assert response.status_code == 204
    assert response.text == ""


def test_paginate(client):
    response = client.get("/items?page[size]=4&page[number]=2")
    assert response.status_code == 200
    assert [d["id"] for d in response.json["data"]] == ["5", "6"]
    assert response.json["meta"] == {
        "count": 6,
        "pagination": {"page": 2, "per_page": 4, "has_next": False, "has_prev": True},
    }


def test_filter_and_sort(client):
    response = client.get("/items?filter=not(equals(name,'a'))&sort=-rank,name")
    assert [d["attributes"]["name"] for d in response.json["data"]] == ["b", "c", "d", "e", "f"]

    response = client.get("/items?filter=equals(rank,2)&filter=lessThan(id,'5')")
    assert [d["id"] for d in response.json["data"]] == ["2"]


def test_fields(client):
    response = client.get("/items/1?fields[item]=name")
    assert response.json["data"]["attributes"] == {"name": "d"}


def test_created_with_location(client):
    response = client.post("/authors", json={"data": {"type": "author", "attributes": {"name": "Ursula"}}})
    assert response.status_code == 201
    assert response.headers["Location"] == "/authors/42"
    top = TopLevel.model_validate(response.json)
    assert top.data is not None and not isinstance(top.data, list)
    assert top.data.id == "42"
    assert top.data.attributes["name"] == "Ursula"


def test_created_location_from_self_link(client):
    response = client.post("/linked_authors", json={"data": {"type": "author", "attributes": {"name": "Ursula"}}})
    assert response.status_code == 201
    assert response.headers["Location"] == "http://localhost/authors/43"


def test_created_without_location(client):
    response = client.post("/unlocated_authors", json={"data": {"type": "author", "attributes": {"name": "Ursula"}}})
    assert response.status_code == 201
    assert "Location" not in response.headers
    assert response.json["data"]["id"] == "44"


def test_query_model_built_in_the_view(client):
    # Without the validated query, the model built in the view gets the pagination from the request
    assert client.get("/pagination?page[size]=5").json == {"size": 5}


def test_plain_view_result_kept(client):
    response = client.get("/plain", headers={"Accept": "*/*"})
    assert response.status_code == 405
    assert response.text == "error"
    assert "application/vnd.api+json" not in response.headers["Content-Type"]
