from unittest import mock
from urllib.parse import urlencode

import pytest

from japyd import MultiResourcesTopLevel, Resource, SingleResourceTopLevel

pytest.importorskip("requests")

from japyd import JapydClient  # noqa: E402


@pytest.fixture()
def japyd_client(client):
    """A JapydClient whose requests are sent to the test application."""

    def request(method, url, *, params=None, headers=None, timeout=None):
        assert timeout == 30
        assert headers["Accept"] == "application/vnd.api+json"
        path = url.removeprefix("http://test")
        response = client.request(method.upper(), f"{path}?{urlencode(params or {})}", headers=headers)
        return mock.Mock(json=lambda: response.json)

    with mock.patch("requests.request", side_effect=request):
        yield JapydClient("http://test/")


def test_many(japyd_client):
    top = japyd_client("get", "/items", params={"filter": "equals(name,'d')"})
    assert isinstance(top, MultiResourcesTopLevel)
    assert [r.id for r in top.data] == ["1"]

    top = japyd_client("get", "/items", params={"filter": "equals(name,'unknown')"})
    assert top.data == []


def test_one(japyd_client):
    top = japyd_client("get", "/items", id="3")
    assert isinstance(top, SingleResourceTopLevel)
    assert isinstance(top.data, Resource)
    assert top.meta == {"count": 1}
    assert top.data.flatten() == {"id": "3", "type": "item", "name": "e", "rank": None}


def test_error(japyd_client):
    top = japyd_client("get", "/items", id="unknown")
    assert top.data is None
    assert top.errors and top.errors[0].status == "404"
