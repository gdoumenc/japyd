"""Minimal JSON:API client, needing the client extra: pip install 'japyd[client]'."""

import typing as t

try:
    import requests
except ImportError as e:  # pragma: no cover
    raise ImportError("JapydClient needs the client extra: pip install 'japyd[client]'") from e

from .jsonapi import JSONAPI_CONTENT_TYPE, MultiResourcesTopLevel, SingleResourceTopLevel


class JapydClient:
    """Minimal JSON:API client.

    An error response is returned as a toplevel with errors, as the JSON:API error document is parsed.
    """

    def __init__(self, url: str, *, timeout: float | None = 30):
        """
        :param url: The base URL of the API.
        :param timeout: The default timeout of the requests, in seconds.
        """
        self.url = url.rstrip("/")
        self.timeout = timeout

    @t.overload
    def __call__(self, method: str, entry: str, /, id: str, **kwargs) -> SingleResourceTopLevel: ...

    @t.overload
    def __call__(self, method: str, entry: str, /, **kwargs) -> MultiResourcesTopLevel: ...

    def __call__(self, method: str, entry: str, /, id=None, **kwargs):
        """Sends a request and returns the parsed document: a single resource with an id, a list otherwise.

        :param method: The HTTP method.
        :param entry: The path of the resources, relative to the base URL: 'articles'.
        :param id: The id of a single resource: 'articles/1'.
        :param kwargs: The arguments of requests.request: params, json, headers...
        """
        kwargs.setdefault("timeout", self.timeout)
        kwargs["headers"] = {"Accept": JSONAPI_CONTENT_TYPE, **kwargs.get("headers", {})}

        url = f"{self.url}/{entry.strip('/')}"
        if id is not None:
            resp = requests.request(method, f"{url}/{id}", **kwargs)
            return SingleResourceTopLevel.model_validate(resp.json())

        resp = requests.request(method, url, **kwargs)
        return MultiResourcesTopLevel.model_validate(resp.json())
