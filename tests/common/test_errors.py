import logging

from japyd import TopLevel


def errors(response, content_type="application/vnd.api+json") -> list:
    assert response.headers["Content-Type"] == content_type
    top = TopLevel.model_validate(response.json)
    assert top.errors
    assert top.data is None
    return top.errors


def test_jsonapi_error(client):
    response = client.get("/errors/jsonapi")
    assert response.status_code == 422
    [error] = errors(response)
    assert error.status == "422"
    assert error.title == "Unprocessable Entity"
    assert error.detail == "exception test"


def test_toplevel_error(client):
    response = client.get("/errors/toplevel")
    assert response.status_code == 422
    [error] = errors(response)
    assert error.title == "title"
    assert error.detail == "detail"


def test_not_found(client):
    # A view result: the JSON:API content type is only given if accepted
    response = client.get("/errors/not_found")
    assert response.status_code == 404
    [error] = errors(response, "application/json")
    assert error.title == "Not Found"
    assert error.detail == "no item"

    response = client.get("/items/unknown")
    assert response.status_code == 404
    [error] = errors(response)
    assert error.title == "Not Found"


def test_unknown_route(client):
    response = client.get("/unknown")
    assert response.status_code == 404
    [error] = errors(response)
    assert error.status == "404"
    assert error.title == "Not Found"


def test_method_not_allowed(client):
    response = client.request("PUT", "/items")
    assert response.status_code == 405
    [error] = errors(response)
    assert error.title == "Method Not Allowed"


def test_unhandled_exception_hidden_and_logged(client, caplog):
    with caplog.at_level(logging.ERROR):
        response = client.get("/errors/exception")
    assert response.status_code == 500
    [error] = errors(response)
    assert error.title == "Internal Server Error"
    assert "abstract" not in response.text
    assert any(r.exc_info and isinstance(r.exc_info[1], NotImplementedError) for r in caplog.records)


def test_unhandled_exception_exposed(client):
    client.expose_errors(True)
    try:
        response = client.get("/errors/exception")
    finally:
        client.expose_errors(False)
    assert response.status_code == 500
    [error] = errors(response)
    assert error.title == "NotImplementedError"
    assert error.detail == "abstract"


def test_wrong_resource_type_conflict(client):
    response = client.post("/authors", json={"data": {"type": "author", "attributes": {"name": "Ursula"}}})
    assert response.status_code == 201

    response = client.post("/authors", json={"data": {"type": "book", "attributes": {"name": "Ursula"}}})
    assert response.status_code == 409
    [error] = errors(response)
    assert error.title == "Conflict"
    assert error.detail == "The resource type must be author, not book."


def test_body_validation_error(client):
    response = client.post("/authors", json={"data": {"attributes": {"name": "Ursula"}}})
    assert response.status_code == 400
    [error] = errors(response)
    assert error.status == "400"
    assert error.title == "Bad Request"
    assert error.source == {"pointer": "/data/type"}


def test_query_validation_error(client):
    response = client.get("/items?page[number]=0")
    assert response.status_code == 400
    [error] = errors(response)
    assert error.source == {"parameter": "page[number]"}


def test_filter_syntax_error(client):
    response = client.get("/items?filter=equals(name")
    assert response.status_code == 422
    [error] = errors(response)
    assert "Wrong filter parameters" in error.detail


def test_filter_on_unknown_attribute(client):
    response = client.get("/items?filter=equals(unknown,'a')")
    assert response.status_code == 400
    errors(response)
