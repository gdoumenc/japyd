"""The query parameters as extracted from the URL by each framework, the filter syntax being tested in the core."""

from urllib.parse import urlencode

import pytest


def parsed(client, params: dict | list) -> dict:
    response = client.get(f"/query?{urlencode(params)}")
    assert response.status_code == 200, response.text
    return response.json


def test_no_parameter(client):
    assert client.get("/query").json == {
        "filters": [],
        "include": [],
        "fields": {},
        "sort": None,
        "pagination": {"number": 1, "size": 20},
        "flatten": None,
    }


def test_filter_encoded(client):
    [query_filter] = parsed(client, {"filter": "equals(name,'Brian O''Connor, Jr')"})["filters"]
    assert query_filter == {"oper": "equals", "attr": "name", "value": "Brian O'Connor, Jr"}


def test_filter_with_plus(client):
    # In a query string '+' is decoded as a space, so it must be encoded as %2B
    [query_filter] = parsed(client, {"filter": "equals(tenant_data.gmp+,true)"})["filters"]
    assert query_filter["attr"] == "tenant_data.gmp+"
    assert query_filter["value"] is True


def test_repeated_filters(client):
    filters = parsed(client, [("filter", "equals(name,'a')"), ("filter", "equals(notice,10)")])["filters"]
    assert [f["attr"] for f in filters] == ["name", "notice"]


def test_filter_array(client):
    filters = parsed(client, {"filter[0]": "equals(attr1,0)", "filter[1]": "any(attr2, 'test', 'other')"})["filters"]
    assert [(f["oper"], f["attr"]) for f in filters] == [("equals", "attr1"), ("any", "attr2")]
    assert filters[1]["value"] == ["test", "other"]


def test_nested_filter(client):
    [query_filter] = parsed(client, {"filter": "and(equals(a,'1'),not(equals(b,null)))"})["filters"]
    assert query_filter["oper"] == "and"
    assert [f["oper"] for f in query_filter["subfilter"]] == ["equals", "not"]


def test_other_parameters(client):
    query = parsed(
        client,
        {
            "include": "author,comments.user",
            "fields[book]": "title,price",
            "sort": "-price,title",
            "page[number]": "2",
            "page[size]": "5",
            "flattenPaths": "author",
        },
    )
    assert query["include"] == ["author", "comments.user"]
    assert query["fields"] == {"book": ["price", "title"]}
    assert query["sort"] == "-price,title"
    assert query["pagination"] == {"number": 2, "size": 5}
    assert query["flatten"] == "author"


@pytest.mark.parametrize("params", [{"page[number]": "0"}, {"page[size]": "x"}])
def test_wrong_pagination(client, params):
    response = client.get(f"/query?{urlencode(params)}")
    assert response.status_code == 400
    assert response.json["errors"][0]["source"] == {"parameter": next(iter(params))}
