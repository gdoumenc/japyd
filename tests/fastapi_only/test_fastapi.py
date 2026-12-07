import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from japyd import JsonApiQueryModel, MultiResourcesTopLevel, Resource, SingleResourceTopLevel, TopLevel
from japyd.fastapi import JsonApiApp, JsonApiQuery, JsonApiResponse, JsonApiRoute, JsonApiRouter, to_response


def test_router_and_route_status_code():
    app = FastAPI()
    JsonApiApp(app)
    router = JsonApiRouter(prefix="/things")

    @router.post("", status_code=201, response_model=SingleResourceTopLevel)
    def create(query: JsonApiQuery):
        return query.one(Resource(type="thing", id="1"))

    @router.get("", response_model=MultiResourcesTopLevel)
    async def get_all(query: JsonApiQuery):
        return query.paginate([Resource(type="thing", id="1")])

    app.include_router(router)
    client = TestClient(app)

    response = client.post("/things")
    assert response.status_code == 201
    assert response.json() == {"data": {"type": "thing", "id": "1", "attributes": {}}, "meta": {"count": 1}}
    assert client.get("/things").json()["meta"]["count"] == 1
    assert all(isinstance(r, JsonApiRoute) for r in router.routes)

    # The response models are documented
    paths = client.get("/openapi.json").json()["paths"]
    assert "SingleResourceTopLevel" in str(paths["/things"]["post"]["responses"])


def test_routes_declared_before():
    app = FastAPI()

    @app.get("/")
    def get():
        return {}

    with pytest.warns(UserWarning, match="call JsonApiApp"):
        JsonApiApp(app)


def test_http_exception_headers():
    app = FastAPI()
    JsonApiApp(app)

    @app.get("/")
    def get():
        raise HTTPException(status_code=429, detail="slow down", headers={"Retry-After": "10"})

    response = TestClient(app).get("/")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "10"
    assert response.json() == {
        "errors": [{"id": "429", "status": "429", "title": "Too Many Requests", "detail": "slow down"}]
    }


def test_application_exception_handler_kept():
    app = FastAPI()
    JsonApiApp(app)

    @app.exception_handler(Exception)
    async def handle(_request, _exc):
        return PlainTextResponse("handled", status_code=503)

    @app.get("/")
    def get():
        raise RuntimeError("boom")

    response = TestClient(app, raise_server_exceptions=False).get("/")
    assert response.status_code == 503
    assert response.text == "handled"


def test_expose_errors_from_debug():
    app = FastAPI(debug=True)
    JsonApiApp(app)

    @app.get("/")
    def get():
        raise RuntimeError("boom")

    response = TestClient(app).get("/")
    assert response.status_code == 500
    assert response.json()["errors"][0]["detail"] == "boom"


def test_query_model_built_in_the_view():
    app = FastAPI()
    JsonApiApp(app)

    @app.get("/")
    def get():
        return {"size": JsonApiQueryModel().pagination.size}

    assert TestClient(app).get("/?page[size]=5").json() == {"size": 5}


def test_to_response():
    top = TopLevel.error(code=409, title="Conflict", detail="exists")
    response = to_response(top)
    assert isinstance(response, JsonApiResponse)
    assert response.status_code == 409
    assert response.headers["content-type"] == "application/vnd.api+json"

    assert to_response(("", 204)).status_code == 204
    assert to_response((TopLevel(), {"X-A": "1"})).headers["x-a"] == "1"
    assert to_response(("text", 400)).body == b"text"
    assert to_response({"a": 1}) == {"a": 1}
    assert to_response((1, 2, 3, 4)) == (1, 2, 3, 4)
    assert to_response(("a", "b")) == ("a", "b")


def test_response_parameter():
    from fastapi import Response

    app = FastAPI()
    JsonApiApp(app)

    @app.get("/")
    def get(response: Response):
        response.headers["X-Total"] = "3"
        response.set_cookie("seen", "1")
        return TopLevel()

    @app.get("/status")
    def get_status(response: Response):
        response.status_code = 202
        return TopLevel(), 200

    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Total"] == "3"
    assert response.cookies["seen"] == "1"
    assert response.json() == {}
    assert client.get("/status").status_code == 202
