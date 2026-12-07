import typing as t
import warnings

from .dotnet import JsonApiBaseModel, JsonApiQueryModel
from .errors import (
    BadRequestError,
    ConflictError,
    JsonApiError,
    NotAcceptableError,
    NotFoundError,
    ServerError,
    UnprocessableEntityError,
    UnsupportedMediaTypeError,
)
from .filter import FilterError
from .jsonapi import (
    Error,
    JsonApiBodyModel,
    Link,
    MultiBodyModel,
    MultiResourcesTopLevel,
    Relationship,
    Resource,
    ResourceIdentifier,
    ResourceTypeError,
    SingleBodyModel,
    SingleResourceTopLevel,
    TopLevel,
    extract_from_resource_identifier,
    extract_relationship,
    flatten_resource,
)

if t.TYPE_CHECKING:
    from .client import JapydClient
    from .flask import JsonApiApp  # noqa: F401 (deprecated, not in __all__)

__all__ = [
    "BadRequestError",
    "ConflictError",
    "Error",
    "FilterError",
    "JapydClient",
    "JsonApiBaseModel",
    "JsonApiBodyModel",
    "JsonApiError",
    "JsonApiQueryModel",
    "Link",
    "MultiBodyModel",
    "MultiResourcesTopLevel",
    "NotAcceptableError",
    "NotFoundError",
    "Relationship",
    "Resource",
    "ResourceIdentifier",
    "ResourceTypeError",
    "ServerError",
    "SingleBodyModel",
    "SingleResourceTopLevel",
    "TopLevel",
    "UnprocessableEntityError",
    "UnsupportedMediaTypeError",
    "extract_from_resource_identifier",
    "extract_relationship",
    "flatten_resource",
]


def __getattr__(name: str) -> t.Any:
    # Imported on demand, as the client and the Flask extension need optional dependencies
    if name == "JapydClient":
        from .client import JapydClient

        return JapydClient
    if name == "JsonApiApp":
        warnings.warn(
            "'from japyd import JsonApiApp' is deprecated, use 'from japyd.flask import JsonApiApp'",
            DeprecationWarning,
            stacklevel=2,
        )
        from .flask import JsonApiApp

        return JsonApiApp
    raise AttributeError(f"module 'japyd' has no attribute {name!r}")
