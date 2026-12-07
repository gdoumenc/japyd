"""JSON:API documents as Pydantic models, and helpers to read their relationships.

See https://jsonapi.org/format/ for the document structure.
"""

from __future__ import annotations

import typing as t
from http import HTTPStatus

from pydantic import (
    AnyUrl,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

JSONAPI_CONTENT_TYPE = "application/vnd.api+json"


class ResourceTypeError(ValueError):
    """The resource type does not match the expected one, converted to 409 Conflict by JsonApiApp."""


class Link(BaseModel):
    """A link object, when a link has meta information."""

    href: str
    meta: dict | None = None


Links = dict[str, AnyUrl | Link | None]


class JsonApi(BaseModel):
    """The jsonapi member, describing the server implementation."""

    version: str | None = None
    meta: dict | None = None


class Error(BaseModel):
    """An error object of an error document."""

    id: str | None = None
    status: str | None = None
    code: str | None = None
    title: str | None = None
    detail: str | None = None
    # Where the error comes from: {"pointer": "/data/attributes/name"} or {"parameter": "sort"}
    source: dict | None = None
    meta: dict | None = None


class ResourceIdentifier(BaseModel):
    """Identifies a resource in a relationship: its type and id."""

    type: str
    id: str
    meta: dict | None = None


class Relationship(BaseModel):
    """A relationship of a resource.

    Its data, the resource linkage, is None for an empty to-one relationship and [] for an empty to-many one. It may
    also be absent, the relationship being given only by its links or meta: has_data is then False.
    """

    data: ResourceIdentifier | list[ResourceIdentifier] | None = None
    links: Links | None = None
    meta: dict | None = None

    @property
    def has_data(self) -> bool:
        """Checks the resource linkage is given, as data null is an empty to-one relationship, not a missing one."""
        return "data" in self.model_fields_set

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        dumped = handler(self)
        if not self.has_data:
            dumped.pop("data", None)
        elif self.data is None:
            # An empty to-one relationship is data null, which must be kept even with exclude_none
            return {"data": None, **dumped}
        return dumped


class Resource(BaseModel):
    """A resource object: its identification, attributes and relationships."""

    type: str
    # The id may be missing in a creation request, the lid then identifies the resource in the request document
    id: str = ""
    lid: str | None = None
    attributes: dict = Field(default_factory=dict)
    relationships: dict[str, Relationship] | None = None
    links: Links | None = None
    meta: dict | None = None

    def flatten(self) -> dict:
        """Returns the attributes with the id and the type, as a plain dict."""
        return {"id": self.id, "type": self.type, **self.attributes}


class TopLevel(BaseModel):
    """A JSON:API document, with resources (data) or errors."""

    data: Resource | list[Resource] | None = None
    errors: list[Error] | None = None
    meta: dict[str, t.Any] | None = None
    jsonapi: JsonApi | None = None
    links: Links | None = None
    included: list[Resource] | None = None

    # The primary data is null for an empty single resource, kept on serialization even with exclude_none
    keep_null_data: t.ClassVar[bool] = False

    @model_validator(mode="after")
    def _check_data_and_errors(self) -> t.Self:
        if self.errors and self.data:
            raise ValueError("The members data and errors MUST NOT coexist in a JSON:API document.")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        dumped = handler(self)
        if self.errors:
            # An error document has no primary data, and so no included resources
            dumped.pop("data", None)
            dumped.pop("included", None)
        elif self.data is None and self.keep_null_data:
            return {"data": None, **dumped}
        return dumped

    @classmethod
    def http_error(cls, e: t.Any) -> tuple[TopLevel, int, dict]:
        """Returns the error document of a JsonApiError, a werkzeug or a Starlette HTTPException, as a view result."""
        from .errors import http_error_parts  # imported here, as the errors module imports this one

        status, title, detail = http_error_parts(e)
        errors = [Error(id=str(status), title=title, detail=detail, status=str(status))]
        return TopLevel(errors=errors), status, {"Content-Type": JSONAPI_CONTENT_TYPE}

    @classmethod
    def error(
        cls, *, code: int | None = None, title: str, detail: str, status: str | None = None
    ) -> tuple[TopLevel, int, dict]:
        """Returns an error document as a view result: TopLevel.error(code=409, title="Conflict", detail="...").

        :param code: The HTTP status, 500 by default. It is also the error id.
        :param status: The status member of the error, the code by default.
        """
        error = Error(id=str(code) if code else None, title=title, detail=detail, status=status or str(code or 500))
        status_code = code or HTTPStatus.INTERNAL_SERVER_ERROR
        return TopLevel(errors=[error]), status_code, {"Content-Type": JSONAPI_CONTENT_TYPE}


class SingleResourceTopLevel(TopLevel):
    """A document with a single resource, or data null, and its count in meta."""

    data: Resource | None = None  # pyright: ignore[reportIncompatibleVariableOverride]

    keep_null_data: t.ClassVar[bool] = True

    @model_validator(mode="after")
    def validate_data(self) -> t.Self:
        if self.meta is None and not self.errors:
            self.meta = {"count": 0 if self.data is None else 1}
        return self

    @classmethod
    def empty(cls, meta=None, jsonapi=None, links=None) -> SingleResourceTopLevel:
        """Returns a document with data null, for an empty to-one relationship."""
        return cls(data=None, meta={"count": 0} if meta is None else meta, jsonapi=jsonapi, links=links)


class MultiResourcesTopLevel(TopLevel):
    """A document with a list of resources, and their count in meta."""

    data: list[Resource] = Field(default_factory=list)  # pyright: ignore[reportIncompatibleVariableOverride]

    @model_validator(mode="after")
    def validate_data(self) -> t.Self:
        if self.meta is None and not self.errors:
            self.meta = {"count": len(self.data)}
        return self

    @classmethod
    def empty(cls, meta=None, jsonapi=None, links=None) -> MultiResourcesTopLevel:
        """Returns a document without resources."""
        return cls(data=[], meta={"count": 0} if meta is None else meta, jsonapi=jsonapi, links=links)


class _JsonApiBodyModel(BaseModel):
    """A JSON:API request document."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    data: Resource | list[Resource] | None = None
    included: list[Resource] | None = Field(default_factory=list)
    meta: dict | None = None
    debug: bool = False

    @model_validator(mode="before")
    @classmethod
    def parse_template(cls, data: t.Any) -> t.Any:
        """Accepts the document in a 'toplevel' member, its other members being added to the document."""
        if isinstance(data, dict) and "toplevel" in data:
            return {**{k: v for k, v in data.items() if k != "toplevel"}, **data["toplevel"]}
        return data


class JsonApiBodyModel(_JsonApiBodyModel):
    """A request document with a single resource or a list of resources."""

    @property
    def attributes(self) -> dict[str, t.Any] | list[dict[str, t.Any]]:
        """The attributes of the resource, or the list of the attributes of the resources."""
        if isinstance(self.data, list):
            return [d.attributes for d in self.data]
        return self.data.attributes if self.data else {}

    @property
    def toplevel(self) -> TopLevel:
        return TopLevel(**self.model_dump())


class SingleBodyModel(_JsonApiBodyModel):
    """A request document with a single resource: POST and PATCH bodies."""

    data: Resource | None = None

    @property
    def attributes(self) -> dict[str, t.Any]:
        """The attributes of the resource, empty if there is no resource."""
        return self.data.attributes if self.data else {}

    @property
    def toplevel(self) -> SingleResourceTopLevel:
        return SingleResourceTopLevel(**self.model_dump())


class MultiBodyModel(_JsonApiBodyModel):
    """A request document with a list of resources."""

    data: list[Resource] = Field(default_factory=list)

    @property
    def attributes(self) -> list[dict[str, t.Any]]:
        """The list of the attributes of the resources."""
        return [d.attributes for d in self.data]

    @property
    def toplevel(self) -> MultiResourcesTopLevel:
        return MultiResourcesTopLevel(**self.model_dump())


# A document to read the relationships from
Document = TopLevel | _JsonApiBodyModel


@t.overload
def extract_relationship(data: dict | str, relationship: str) -> list[dict] | dict | None: ...


@t.overload
def extract_relationship(data: TopLevel, relationship: Relationship | str) -> list[Resource] | Resource | None: ...


@t.overload
def extract_relationship(data: SingleBodyModel, relationship: Relationship | str) -> Resource | None: ...


@t.overload
def extract_relationship(data: MultiBodyModel, relationship: Relationship | str) -> list[Resource]: ...


@t.overload
def extract_relationship(data: Document, relationship: Relationship | str) -> list[Resource] | Resource | None: ...


def extract_relationship(
    data, relationship: Relationship | str
) -> list[Resource] | Resource | list[dict] | dict | None:
    """Returns the included resources of a relationship of the primary data.

    Returns None for an empty to-one relationship, a list for a to-many one or for a list of primary resources, and
    dicts if the document is given as a dict or a JSON string. Raises AttributeError if a relationship or a resource is
    missing.

    :param data: The document, as a model, a dict or a JSON string.
    :param relationship: The relationship, or the relationship path with '.' for nested ones: 'lines.product'.
    """
    as_dict = isinstance(data, dict | str)
    document = _to_toplevel(data) if as_dict else data

    if isinstance(relationship, str):
        identifiers = get_relation_identifiers(document, document.data, relationship)
    elif isinstance(relationship, Relationship):
        identifiers = _relationship_data(relationship, "relationship")
    else:
        raise TypeError(f"Wrong relationship structure: {type(relationship)}.")

    if isinstance(identifiers, list):
        # Keyed by type and id, as a resource may be related several times
        resources = {(r.type, r.id): r for r in (extract_from_resource_identifier(document, i) for i in identifiers)}
        return [r.model_dump() for r in resources.values()] if as_dict else list(resources.values())

    if identifiers is None:
        return None
    resource = extract_from_resource_identifier(document, identifiers)
    return resource.model_dump() if as_dict else resource


@t.overload
def flatten_resource(
    res: Resource | SingleResourceTopLevel,
    *,
    toplevel: TopLevel | None = None,
    pattern: str | None = None,
) -> dict: ...


@t.overload
def flatten_resource(
    res: list[Resource] | MultiResourcesTopLevel,
    *,
    toplevel: TopLevel | None = None,
    pattern: str | None = None,
) -> list[dict]: ...


def flatten_resource(
    res: Resource | SingleResourceTopLevel | list[Resource] | MultiResourcesTopLevel,
    *,
    toplevel: TopLevel | None = None,
    pattern: str | None = None,
) -> dict | list[dict]:
    """Returns the resource as a plain dict: its type, id and attributes, with its related resources merged in.

    The pattern is a comma separated list of relationship paths to merge, taken from the included resources:

    - 'author' merges the author relationship as a dict (a list of dicts for a to-many, None if empty)
    - 'order.lines.product' merges the order, its lines in the order and the product in each line
    - 'lines.product|page' merges the product and the page of each line
    - 'tenant?' merges the tenant if the resource has this relationship, and skips it otherwise

    Raises AttributeError if a relationship is missing or its resource is not included.

    :param res: The resource, a list of resources, or a document.
    :param toplevel: The document with the included resources, required with a pattern if res is not a document.
    :param pattern: The relationship paths to merge.
    """
    if isinstance(res, TopLevel):
        data = res.data
        if toplevel is None:
            toplevel = res
    else:
        data = res

    if isinstance(data, list):
        return [flatten_resource(r, toplevel=toplevel, pattern=pattern) for r in data]

    if not data:
        return {}

    flat = {"type": data.type, "id": data.id, **data.attributes}
    if not pattern:
        return flat

    if toplevel is None:
        raise ValueError("flatten_resource: toplevel must be provided if pattern is specified.")

    for path in pattern.split(","):
        _flatten_path(toplevel, data, flat, path.strip())
    return flat


def extract_from_resource_identifier(toplevel: Document, identifier: ResourceIdentifier) -> Resource:
    """Returns the included resource of a resource identifier, raising AttributeError if it is not included.

    :param toplevel: The document with the included resources.
    :param identifier: The resource identifier, or a resource, a dict or a JSON string with the type and id.
    """
    document = _to_toplevel(toplevel)
    ident = _to_identifier(identifier)
    resource = next((r for r in document.included or () if r.type == ident.type and r.id == ident.id), None)
    if resource is None:
        raise AttributeError(f"Cannot extract identifier {ident} from {document}")
    return resource


def get_relation_identifiers(
    toplevel: Document, data: Resource | list[Resource] | None, relationship: str
) -> ResourceIdentifier | list[ResourceIdentifier] | None:
    """Returns the resource linkage of a relationship path of the resources, as a single list for several resources."""
    if isinstance(data, list):
        flat_list: list[ResourceIdentifier] = []
        for d in data:
            rel = get_relation_identifiers(toplevel, d, relationship)
            if isinstance(rel, list):
                flat_list.extend(rel)
            elif rel is not None:
                flat_list.append(rel)
        return flat_list

    if "." not in relationship:
        if data is None or not data.relationships or relationship not in data.relationships:
            raise AttributeError(f"Cannot extract relationship {relationship} from {toplevel}")
        return _relationship_data(data.relationships[relationship], relationship)

    # A nested relationship is taken from the resources of its parent path
    parent, last = relationship.rsplit(".", 1)
    res = extract_relationship(toplevel, parent)
    if res is None:
        return None
    return get_relation_identifiers(toplevel, res, last)


def _relationship_data(rel: Relationship, name: str) -> ResourceIdentifier | list[ResourceIdentifier] | None:
    """Returns the resource linkage of the relationship, raising AttributeError if it is not given (only links)."""
    if not rel.has_data:
        raise AttributeError(f"No resource linkage in relationship {name}, its data is not given: {rel.links}")
    return rel.data


def _to_toplevel(toplevel: t.Any) -> TopLevel:
    """Returns the document as a TopLevel, from a request document, a dict or a JSON string."""
    if isinstance(toplevel, TopLevel):
        return toplevel
    if isinstance(toplevel, _JsonApiBodyModel):
        # Already validated: no need to validate the resources again
        return TopLevel.model_construct(data=toplevel.data, included=toplevel.included, meta=toplevel.meta)
    if isinstance(toplevel, dict):
        return TopLevel.model_validate(toplevel)
    if isinstance(toplevel, str):
        return TopLevel.model_validate_json(toplevel)
    raise TypeError(f"Wrong toplevel structure: no data available for {type(toplevel)}.")


def _to_identifier(identifier: t.Any) -> ResourceIdentifier:
    """Returns the resource identifier from a resource, a dict or a JSON string."""
    if isinstance(identifier, ResourceIdentifier):
        return identifier
    if isinstance(identifier, Resource):
        return ResourceIdentifier(type=identifier.type, id=identifier.id, meta=identifier.meta)
    if isinstance(identifier, dict):
        return ResourceIdentifier.model_validate(identifier)
    if isinstance(identifier, str):
        return ResourceIdentifier.model_validate_json(identifier)
    raise TypeError(f"Wrong resource identifier structure: {type(identifier)}.")


def _flatten_path(toplevel: Document, res: Resource, flat: dict, path: str) -> None:
    """Merges in flat the related resources of the path: 'author', 'order.lines.product|page', 'tenant?'."""
    name, _, rest = path.partition(".")
    if not rest:
        for alternative in name.split("|"):
            _flatten_relationship(toplevel, res, flat, alternative)
        return

    # The rest of the path is merged in each flattened related resource
    for related_res, related_flat in _flatten_relationship(toplevel, res, flat, name):
        _flatten_path(toplevel, related_res, related_flat, rest)


def _flatten_relationship(toplevel: Document, res: Resource, flat: dict, name: str) -> list[tuple[Resource, dict]]:
    """Merges in flat the related resources of the relationship, and returns them with their flattened dict.

    An optional relationship, ending with '?', is skipped if the resource has not this relationship or its data.
    """
    optional = name.endswith("?")
    name = name.removesuffix("?")

    # A resource without relationships (e.g. restricted by fields[...]) has none of them
    rel = (res.relationships or {}).get(name)
    if optional and (rel is None or not rel.has_data):
        return []
    if rel is None:
        raise AttributeError(f"Relationship {name} not found in resource {res.type} {res.id}")

    data = _relationship_data(rel, name)
    if data is None:
        flat[name] = None
        return []

    related = [extract_from_resource_identifier(toplevel, i) for i in (data if isinstance(data, list) else [data])]
    flattened = [{"type": r.type, "id": r.id, **r.attributes} for r in related]
    flat[name] = flattened if isinstance(data, list) else flattened[0]
    return list(zip(related, flattened, strict=True))
