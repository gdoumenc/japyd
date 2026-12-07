"""The same tests run on the Flask and the FastAPI applications, through a common client."""

import importlib
import importlib.util
import json
import typing as t
from dataclasses import dataclass

import pytest

FRAMEWORKS = {"flask": "flask_pydantic", "fastapi": "fastapi"}


@dataclass
class HttpResponse:
    status_code: int
    headers: t.Mapping[str, str]
    text: str

    @property
    def json(self) -> t.Any:
        try:
            return json.loads(self.text)
        except ValueError:
            return None


class Client:
    def __init__(self, framework: str):
        self.framework = framework
        self.module = importlib.import_module(f".{framework}_app", __package__)
        if framework == "flask":
            self._client = self.module.app.test_client()
        else:
            from fastapi.testclient import TestClient

            self._client = TestClient(self.module.app)

    def expose_errors(self, value: bool) -> None:
        self.module.expose_errors(value)

    def request(self, method: str, url: str, *, json=None, data=None, content_type=None, headers=None) -> HttpResponse:
        headers = dict(headers or {})
        if self.framework == "flask":
            resp = self._client.open(
                url, method=method, json=json, data=data, content_type=content_type, headers=headers
            )
            return HttpResponse(resp.status_code, resp.headers, resp.get_data(as_text=True))

        if content_type:
            headers["Content-Type"] = content_type
        resp = self._client.request(method, url, json=json, content=data, headers=headers)
        return HttpResponse(resp.status_code, resp.headers, resp.text)

    def get(self, url: str, **kwargs) -> HttpResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> HttpResponse:
        return self.request("POST", url, **kwargs)

    def delete(self, url: str, **kwargs) -> HttpResponse:
        return self.request("DELETE", url, **kwargs)


@pytest.fixture(
    params=[
        pytest.param(
            name,
            marks=pytest.mark.skipif(importlib.util.find_spec(module) is None, reason=f"{name} is not installed"),
        )
        for name, module in FRAMEWORKS.items()
    ]
)
def client(request) -> Client:
    return Client(request.param)
