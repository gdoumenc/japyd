"""JSON:API media type negotiation, framework independent."""

from __future__ import annotations

from .errors import NotAcceptableError, UnsupportedMediaTypeError
from .jsonapi import JSONAPI_CONTENT_TYPE

# No extension is supported, and the profiles may be ignored, so only the profile parameter is allowed
SUPPORTED_MEDIA_TYPE_PARAMETERS = {"profile"}


def parse_media_type(value: str) -> tuple[str, dict[str, str]]:
    """Returns the lower case media type and its parameters: 'text/html; charset="utf-8"' gives text/html, charset."""
    mimetype, *parts = _split_unquoted(value, ";")
    params = {}
    for part in parts:
        key, _, param = part.partition("=")
        key = key.strip().lower()
        if key:
            params[key] = _unquote(param.strip())
    return mimetype.strip().lower(), params


def accepted_jsonapi_parameters(accept: str | None) -> list[dict[str, str]]:
    """Returns the media type parameters of each JSON:API media type instance of the accept header.

    The quality parameter is not a media type parameter, and an instance with a zero quality is not accepted.
    """
    accepted = []
    for value in _split_unquoted(accept or "", ","):
        mimetype, params = parse_media_type(value)
        if mimetype != JSONAPI_CONTENT_TYPE:
            continue
        quality = params.pop("q", None)
        if quality is not None and _is_zero(quality):
            continue
        accepted.append(params)
    return accepted


def check_media_types(content_type: str | None, accept: str | None) -> None:
    """Checks the JSON:API media type parameters of a request, as required by the specification.

    Raises UnsupportedMediaTypeError (415) if the request content type has a parameter other than profile, and
    NotAcceptableError (406) if all the JSON:API media type instances of the accept header have such parameters.
    """
    if content_type:
        mimetype, params = parse_media_type(content_type)
        if mimetype == JSONAPI_CONTENT_TYPE and set(params) - SUPPORTED_MEDIA_TYPE_PARAMETERS:
            msg = f"The JSON:API media type only supports the profile parameter: {content_type}"
            raise UnsupportedMediaTypeError(msg)

    accepted = accepted_jsonapi_parameters(accept)
    if accepted and all(set(params) - SUPPORTED_MEDIA_TYPE_PARAMETERS for params in accepted):
        msg = "The JSON:API media type is only accepted with unsupported parameters or extensions"
        raise NotAcceptableError(msg)


def wants_jsonapi(accept: str | None) -> bool:
    """Checks the accept header has the exact JSON:API media type, as a wildcard like */* must not change it."""
    return any(set(params) <= SUPPORTED_MEDIA_TYPE_PARAMETERS for params in accepted_jsonapi_parameters(accept))


def _split_unquoted(value: str, separator: str) -> list[str]:
    """Splits on the separator outside quoted strings."""
    parts = []
    start = 0
    in_quote = False
    escaped = False
    for i, c in enumerate(value):
        if escaped:
            escaped = False
        elif c == "\\" and in_quote:
            escaped = True
        elif c == '"':
            in_quote = not in_quote
        elif c == separator and not in_quote:
            parts.append(value[start:i])
            start = i + 1
    parts.append(value[start:])
    return parts


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return value


def _is_zero(quality: str) -> bool:
    try:
        return float(quality) == 0
    except ValueError:
        return False
