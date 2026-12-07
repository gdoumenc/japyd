"""Filters applied on a model in a view, the model being Example(name="Brian O'Connor", notice=10)."""

from urllib.parse import urlencode

import pytest


def get(client, query_filter: str) -> dict | None:
    response = client.get(f"/examples?{urlencode({'filter': query_filter})}")
    assert response.status_code == 200, response.text
    return response.json["data"]


@pytest.mark.parametrize(
    "query_filter",
    [
        "equals(name,'Brian O''Connor')",
        "contains(name,'rian')",
        "startsWith(name,'Brian')",
        "endsWith(name,'Connor')",
        "containsIgnoreCase(name,'BRIAN')",
        "containsIgnoreCase(name,'connor')",
        "startsWithIgnoreCase(name,'brian')",
        "endsWithIgnoreCase(name,'CONNOR')",
        "greaterThan(notice,5)",
        "and(lessThan(notice,11),not(equals(name,'Brian')))",
    ],
)
def test_match(client, query_filter):
    data = get(client, query_filter)
    assert data is not None
    assert data["attributes"] == {"name": "Brian O'Connor", "notice": 10}


@pytest.mark.parametrize(
    "query_filter",
    [
        "not(equals(name,'Brian O''Connor'))",
        "contains(name,'BRIAN')",
        "startsWith(name,'brian')",
        "endsWith(name,'CONNOR')",
        "lessThan(notice,5)",
    ],
)
def test_no_match(client, query_filter):
    response = client.get(f"/examples?{urlencode({'filter': query_filter})}")
    assert response.json == {"data": None, "meta": {"count": 0}}


def test_all_filters_must_match(client):
    url = "/examples?" + urlencode([("filter", "equals(name,'Brian O''Connor')"), ("filter", "equals(notice,10)")])
    assert client.get(url).json["data"] is not None

    url = "/examples?" + urlencode([("filter", "equals(name,'Brian O''Connor')"), ("filter", "equals(notice,11)")])
    assert client.get(url).json["data"] is None


def test_match_on_a_body_model(client):
    response = client.post("/examples", json={})
    assert response.json["data"]["attributes"]["notice"] == 10

    response = client.post("/examples", json={"data": {"notice": 15}})
    assert response.json["data"]["attributes"]["notice"] == 15

    url = "/examples?" + urlencode({"filter": "greaterOrEqual(notice, 15)"})
    assert client.post(url, json={"data": {"notice": 15}}).json["data"]["attributes"]["notice"] == 15
    assert client.post(url, json={"data": {"notice": 14}}).json["data"] is None
