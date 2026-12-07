"""Pydantic models as JSON:API resources: conversion to resources, and attribute resolution for the filters."""

from __future__ import annotations

import inspect
import operator
import types
import typing as t

from pydantic import AnyUrl, BaseModel, TypeAdapter, ValidationError

from .filter import FilterError, Oper
from .jsonapi import Link, Relationship, Resource, ResourceIdentifier, ResourceTypeError, flatten_resource

if t.TYPE_CHECKING:
    from .dotnet import JsonApiQueryModel

_UNKNOWN = object()

# Operators for which the filter value is converted to the attribute type
_TYPED_OPERS = {Oper.EQUALS, Oper.ANY, Oper.LESS_THAN, Oper.LESS_OR_EQUAL, Oper.GREATER_THAN, Oper.GREATER_OR_EQUAL}
_NOT_CONVERTED_TYPES = (str, list, tuple, set, dict, BaseModel)

# Comparisons of the attribute value (first argument) with the filter value, equals and any being handled apart
_COMPARISONS: dict[Oper, t.Callable[[t.Any, t.Any], bool]] = {
    Oper.LESS_THAN: operator.lt,
    Oper.LESS_OR_EQUAL: operator.le,
    Oper.GREATER_THAN: operator.gt,
    Oper.GREATER_OR_EQUAL: operator.ge,
    Oper.CONTAINS: lambda attr, value: value in attr,
    Oper.STARTS_WITH: lambda attr, value: attr.startswith(value),
    Oper.ENDS_WITH: lambda attr, value: attr.endswith(value),
    Oper.CONTAINS_IGNORE_CASE: lambda attr, value: value.lower() in attr.lower(),
    Oper.STARTS_WITH_IGNORE_CASE: lambda attr, value: attr.lower().startswith(value.lower()),
    Oper.ENDS_WITH_IGNORE_CASE: lambda attr, value: attr.lower().endswith(value.lower()),
}

_SEQUENCE_TYPES = (list, tuple, set)


_TYPE_ADAPTERS: dict[type, TypeAdapter] = {}


def _type_adapter(type_: type) -> TypeAdapter:
    """Returns the cached type adapter of a type, as building one is costly."""
    if type_ not in _TYPE_ADAPTERS:
        _TYPE_ADAPTERS[type_] = TypeAdapter(type_)
    return _TYPE_ADAPTERS[type_]


def _convert(value: t.Any, attr_value: t.Any, attr: str) -> t.Any:
    """Converts a string filter value to the type of the attribute value, as JsonApiDotNetCore does.

    Allows filtering dates, datetimes, decimals, UUIDs or enums with a quoted string: greaterThan(created,'2024-01-01').
    """
    if not isinstance(value, str) or attr_value is None or isinstance(attr_value, _NOT_CONVERTED_TYPES):
        return value
    try:
        return _type_adapter(type(attr_value)).validate_python(value)
    except ValidationError as e:
        msg = f"Cannot convert {value!r} to the type {type(attr_value).__name__} of {attr}"
        raise FilterError(msg) from e


class JsonApiBaseModel(BaseModel):
    """Base model for JSON:API resources.

    The type is the jsonapi_type class variable, and the id the id field, or the jsonapi_id property if overridden.
    A field typed as another JsonApiBaseModel, or a list of them, is a relationship; any other field is an attribute.
    """

    jsonapi_type: t.ClassVar[str] = "jsonapi.type.undefined"

    @property
    def jsonapi_id(self) -> str:
        """The resource id: the id field by default."""
        return getattr(self, "id", "")

    @property
    def links(self) -> dict[str, AnyUrl | Link | None] | None:
        """The resource links, none by default. Its 'self' link is the default Location of a created resource."""
        return None

    @classmethod
    def from_resource(cls, res: Resource) -> t.Self:
        """Validates the resource of a request document into the model, from its id and attributes.

        Raises ResourceTypeError (409 Conflict) if the resource type is not the model one.
        """
        if res.type != cls.jsonapi_type:
            raise ResourceTypeError(f"The resource type must be {cls.jsonapi_type}, not {res.type}.")
        return cls.model_validate(flatten_resource(res))

    def as_resource(
        self, included: list[Resource], query: JsonApiQueryModel, *, key_prefix: str | None = None
    ) -> Resource:
        """Converts the model into a JSON:API resource, adding the related resources requested by include in included.

        :param included: The included resources, completed with the related resources.
        :param query: The query, giving the include paths and the sparse fieldsets.
        :param key_prefix: The relationship path of this resource, to match the nested include paths.
        """
        jsonapi_id = self.jsonapi_id
        # The type may also be declared as a pydantic field with a default
        jsonapi_type = (
            self.jsonapi_type if isinstance(self.jsonapi_type, str) else getattr(self.jsonapi_type, "default", "")
        )
        if not isinstance(jsonapi_id, str):
            raise TypeError("The resource must have a string as id.")
        if not isinstance(jsonapi_type, str):
            raise TypeError("The resource must have a string as type.")
        relationships: dict[str, Relationship] = {}

        def _add_in_included(value, prefixed_key: str) -> ResourceIdentifier:
            """Adds the value in the included list if it is included in the query and returns a ResourceIdentifier."""
            # A resource identifier has no attributes to include, its resource is supposed to be included elsewhere
            if query.include and prefixed_key in query.include and isinstance(value, JsonApiBaseModel):
                # Converted even if already included, as its own related resources depend on the include path
                resource = value.as_resource(included, query, key_prefix=prefixed_key)
                if not any(r.type == resource.type and r.id == resource.id for r in included):
                    included.append(resource)
            if isinstance(value, ResourceIdentifier):
                return value
            return ResourceIdentifier(type=value.jsonapi_type, id=value.jsonapi_id)

        fields = query.get_fields(jsonapi_type) if query else None

        # The fields typed as resources are relationships, unless annotated "as_attribute"
        excluded_attributes = {"id", "type"}
        for key, f in type(self).model_fields.items():
            if fields is not None and key not in fields:
                continue
            if "as_attribute" in f.metadata or not _relationship_types(f.annotation):
                continue

            value = getattr(self, key)
            prefixed_key = f"{key_prefix}.{key}" if key_prefix else key
            data: ResourceIdentifier | list[ResourceIdentifier] | None
            if value is None:
                # Still a relationship when empty: [] for a to-many, null for a to-one
                data = [] if _is_to_many(f.annotation) else None
            elif isinstance(value, list):
                data = [_add_in_included(v, prefixed_key) for v in value]
            else:
                data = _add_in_included(value, prefixed_key)
            relationships[key] = Relationship(data=data)
            excluded_attributes.add(key)

        attributes = self.model_dump(include=fields, exclude=excluded_attributes)
        return Resource(
            id=jsonapi_id,
            type=jsonapi_type,
            attributes=attributes,
            relationships=relationships or None,
            links=self.links,
        )

    @classmethod
    def has_relationship_path(cls, path: str) -> bool:
        """Checks the dotted path is a chain of relationships of the model, as an include path: lines.product."""
        classes: list[type[JsonApiBaseModel]] = [cls]
        for name in path.split("."):
            next_classes: list[type[JsonApiBaseModel]] = []
            for c in classes:
                f = c.model_fields.get(name)
                if f is not None and "as_attribute" not in f.metadata:
                    next_classes.extend(_relationship_types(f.annotation))
            if not next_classes:
                return False
            classes = next_classes
        return True

    def resolve_attr(self, attr: str) -> t.Any:
        """Returns the attribute value, following the to-one relationships if the attribute is a dotted path.

        A dict attribute (JSON value) is followed by its keys, a missing key giving None.
        Raises FilterError if the attribute is unknown or the path goes through a to-many relationship.
        """
        value: t.Any = self
        for name in attr.split("."):
            if value is None:
                return None
            if isinstance(value, list):
                raise FilterError(f"Cannot filter on {attr} through a to-many relationship, use has instead")
            if isinstance(value, dict):
                value = value.get(name)
                continue
            if not _is_public_attribute(value, name):
                raise FilterError(f"Unknown attribute {attr}")
            value = getattr(value, name, _UNKNOWN)
            if value is _UNKNOWN or callable(value):
                raise FilterError(f"Unknown attribute {attr}")
        return value

    def match(self, oper: Oper, attr: str, value: t.Any) -> bool:
        """Checks the attribute matches the filter operator and value: match(Oper.GREATER_THAN, "price", 10).

        A string value is converted to the attribute type for equality, any and ordering operators.
        Raises FilterError if the attribute is unknown or the operator cannot be applied.
        """
        attr_value = self.resolve_attr(attr)
        if oper in _TYPED_OPERS:
            if oper == Oper.ANY:
                value = [_convert(v, attr_value, attr) for v in value]
            else:
                value = _convert(value, attr_value, attr)

        if oper == Oper.EQUALS:
            return attr_value == value
        if oper == Oper.ANY:
            return attr_value in value

        comparison = _COMPARISONS.get(oper)
        # As in SQL, a null value is never ordered or contained
        if comparison is None or attr_value is None or value is None:
            return False
        try:
            return comparison(attr_value, value)
        except (TypeError, AttributeError) as e:
            raise FilterError(f"Cannot apply {oper} on {attr} with value {value!r}") from e


class JapydDictBaseModel(JsonApiBaseModel):
    """Base model for resources whose JSON:API type is given by their 'type' field, not by a class variable."""

    @property
    def jsonapi_type(self) -> str:
        return getattr(self, "type", "")

    @jsonapi_type.setter
    def jsonapi_type(self, value: str) -> None:  # type: ignore
        raise AttributeError("Cannot change the type of a resource.")


def _is_public_attribute(value: t.Any, name: str) -> bool:
    """Checks the name is a field, a computed field or a property, to forbid internals like model_config."""
    if name.startswith("_"):
        return False
    if not isinstance(value, BaseModel):
        return True
    cls = type(value)
    if name in cls.model_fields or name in cls.model_computed_fields:
        return True
    return isinstance(inspect.getattr_static(cls, name, None), property)


def _annotation_args(annotation: t.Any) -> list[t.Any]:
    """Returns the types of an annotation, unwrapping the unions."""
    if t.get_origin(annotation) in (t.Union, types.UnionType):
        return [a for arg in t.get_args(annotation) for a in _annotation_args(arg)]
    return [annotation]


def _is_to_many(annotation: t.Any) -> bool:
    """Checks the annotation is a collection: list[Line] or list[Line] | None."""
    return any(t.get_origin(a) in _SEQUENCE_TYPES for a in _annotation_args(annotation))


def _relationship_types(annotation: t.Any) -> tuple[type[JsonApiBaseModel], ...]:
    """Returns the resource models of an annotation, empty if not a relationship: list[Line] gives Line, and
    Tenant | ResourceIdentifier | None gives Tenant.
    """
    result: list[type[JsonApiBaseModel]] = []
    for arg in _annotation_args(annotation):
        if t.get_origin(arg) in _SEQUENCE_TYPES:
            result.extend(_relationship_types(t.get_args(arg)[0]))
        elif isinstance(arg, type) and issubclass(arg, JsonApiBaseModel):
            result.append(arg)
    return tuple(result)
