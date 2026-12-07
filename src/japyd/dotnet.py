"""JSON:API query parameters, with the JsonApiDotNetCore filter syntax, and the documents built from them.

JsonApiQueryModel is validated from the query parameters (fields, filter, include, sort, page, flattenPaths), selects
and sorts the models, and builds the response documents: one, one_or_none, created, paginate.
"""

from __future__ import annotations

import re
import types
import typing as t
import warnings
from http import HTTPStatus

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .context import get_query_args
from .errors import BadRequestError, NotFoundError, ServerError, UnprocessableEntityError
from .filter import FilterError, Oper
from .jsonapi import (
    Error,
    Link,
    MultiResourcesTopLevel,
    Resource,
    SingleResourceTopLevel,
    TopLevel,
    flatten_resource,
)
from .models import JsonApiBaseModel

FIELDS_REGEXP = re.compile(r"fields\[(.*)]")

# Implementation specific query parameter, with an uppercase letter as required by the JSON:API specification
FLATTEN_PARAMETER = "flattenPaths"

NUMERIC_REGEXP = r"[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?"
# Any character except the filter syntax delimiters, to allow keys like 'gmp+' in a JSON attribute
IDENTIFIER_REGEXP = r"([^\s(),']+)"
KEYWORD_VALUES: dict[str, bool | None] = {"null": None, "true": True, "false": False}
VALUE_REGEXP = rf"(?P<value>'([^']|'')*')|(?P<numeric>{NUMERIC_REGEXP})|(?P<other_attr>{IDENTIFIER_REGEXP})"
OPER_REGEXP = (
    rf"({Oper.EQUALS}|{Oper.LESS_THAN}"
    rf"|{Oper.LESS_OR_EQUAL}|{Oper.GREATER_THAN}|{Oper.GREATER_OR_EQUAL}"
    rf"|{Oper.CONTAINS}|{Oper.STARTS_WITH}|{Oper.ENDS_WITH}"
    rf"|{Oper.CONTAINS_IGNORE_CASE}|{Oper.STARTS_WITH_IGNORE_CASE}|{Oper.ENDS_WITH_IGNORE_CASE})"
)
LIST_OPER_REGEXP = rf"({Oper.ANY})"
LIST_VALUES_REGEXP = rf"(('([^']|'')*')|{NUMERIC_REGEXP})"
FILTER_REGEXP = (
    rf"(?P<oper>{OPER_REGEXP})\s*[(]\s*(?P<attr>{IDENTIFIER_REGEXP})\s*,\s*({VALUE_REGEXP})\s*[)]"
    rf"|(?P<list_oper>{LIST_OPER_REGEXP})\s*[(]\s*(?P<list_attr>{IDENTIFIER_REGEXP})\s*,"
    rf"\s*(?P<values>{LIST_VALUES_REGEXP}(\s*[,]\s*{LIST_VALUES_REGEXP}\s*)*)\s*[)]"
)
COMPILED_FILTER_REGEXP = re.compile(rf"^\s*{FILTER_REGEXP}\s*$")

# Arguments of logical operators may be nested, so they are split by _split_arguments and not by the regexp
LOGICAL_REGEXP = rf"^\s*(?P<oper>{Oper.NOT}|{Oper.OR}|{Oper.AND}|{Oper.HAS})\s*[(](?P<args>.*)[)]\s*$"
COMPILED_LOGICAL_REGEXP = re.compile(LOGICAL_REGEXP)
COMPILED_IDENTIFIER_REGEXP = re.compile(IDENTIFIER_REGEXP)

UNION_TYPES = (t.Union, types.UnionType)

# Maximum nesting of logical operators, to avoid a recursion error on a malicious filter
MAX_FILTER_DEPTH = 32


class JsonApiPagination(BaseModel):
    """Pagination given by the page[number] (from 1) and page[size] query parameters."""

    number: int = Field(default=1, ge=1)
    size: int = Field(default=20, ge=1)
    total: int | None = None


class JsonApiQueryFilter(BaseModel):
    """A parsed filter expression: a comparison on an attribute, or a logical operator on subfilters."""

    model_config = ConfigDict(str_strip_whitespace=True)

    oper: Oper
    subfilter: tuple[JsonApiQueryFilter, ...] | JsonApiQueryFilter | None = None
    attr: str | None = None
    value: bool | str | float | int | list | None = None
    other_attr: str | None = None

    @model_validator(mode="before")
    def parse_value(cls, data: t.Any) -> t.Any:
        """Converts the raw values of the any operator to strings or numbers; a subfilter instance is kept as is."""
        if isinstance(data, dict) and data["oper"] == Oper.ANY:
            data["value"] = [_to_string_or_numeric(v) for v in data["value"]]
        return data

    def match(self, model) -> bool:
        """Checks if the model matches the filter, raising FilterError if it cannot be applied on the model."""
        if self.oper == Oper.NOT:
            assert isinstance(self.subfilter, JsonApiQueryFilter)
            return not self.subfilter.match(model)
        if self.oper == Oper.AND:
            assert isinstance(self.subfilter, tuple)
            return all(f.match(model) for f in self.subfilter)
        if self.oper == Oper.OR:
            assert isinstance(self.subfilter, tuple)
            return any(f.match(model) for f in self.subfilter)
        if self.oper == Oper.HAS:
            # As JsonApiDotNetCore: has(collection) or has(collection, filter on the collection items)
            assert self.attr is not None
            collection = model.resolve_attr(self.attr) or []
            if self.subfilter is None:
                return len(collection) > 0
            assert isinstance(self.subfilter, JsonApiQueryFilter)
            if any(not isinstance(item, JsonApiBaseModel) for item in collection):
                msg = f"Filter has({self.attr}, ...) is only allowed on a collection of resources, use contains instead"
                raise FilterError(msg)
            return any(self.subfilter.match(item) for item in collection)

        # Comparison with another attribute of the model
        value = model.resolve_attr(self.other_attr) if self.other_attr else self.value
        return model.match(self.oper, self.attr, value)


JsonApiQueryFilter.model_rebuild()


class JsonApiQueryModel(BaseModel):
    """JSON:API query parameters, validated from the request by the Flask or FastAPI integration.

    Selects and sorts the models with the filter and sort parameters, and builds the response documents with the
    fields, include and flattenPaths parameters and the pagination.
    """

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    fields: dict[str, list[str]] = Field(default_factory=dict)
    filter: str | list[str] = Field(default_factory=list)
    filters: list[JsonApiQueryFilter] = Field(default_factory=list)
    include: set[str] = Field(default_factory=set)
    sort: str | None = None
    pagination: JsonApiPagination = Field(default_factory=lambda: JsonApiPagination())
    # Given by the flattenPaths query parameter, the former flatten name being reserved by the JSON:API specification
    flatten: str | None = None

    @classmethod
    def from_query_params(cls, params: t.Iterable[tuple[str, str]]) -> t.Self:
        """Returns the query model from the query parameters, as (name, value) pairs in the request order.

        A repeated parameter is a list for a list or set field, like filter or include, and its first value otherwise.
        """
        data: dict[str, t.Any] = {}
        for key, value in params:
            if _is_sequence_field(cls, key):
                data.setdefault(key, []).append(value)
            else:
                data.setdefault(key, value)
        return cls.model_validate(data)

    def get_fields(self, jsonapi_type) -> set[str] | None:
        """Returns the list of fields to dump for the given JSON API type."""
        if self.fields and jsonapi_type:
            values = self.fields.get(jsonapi_type)
            if values:
                return set(values)
        return None

    def match(self, model: JsonApiBaseModel):
        """Checks if the model matches the query filters.

        Raises BadRequestError (400) if a filter cannot be applied on the model.
        """
        try:
            for filter in self.filters:
                if not filter.match(model):
                    return False
        except FilterError as e:
            raise BadRequestError(str(e)) from e
        return True

    def sort_values(self, values: t.Iterable[JsonApiBaseModel]) -> list[JsonApiBaseModel]:
        """Returns the values sorted as defined by the sort parameter: sort=-created,title.

        As JsonApiDotNetCore, a '-' prefix sorts descending, and null values are lower than any other value.
        Raises BadRequestError (400) if an attribute is unknown or the values cannot be compared.
        """
        result = list(values)
        if not self.sort:
            return result

        keys = [k.strip() for k in self.sort.split(",")]
        if any(not k or k == "-" for k in keys):
            raise UnprocessableEntityError(f"Wrong sort parameters: {self.sort}")

        # Stable sorts applied from the last key to the first one
        try:
            for key in reversed(keys):
                descending = key.startswith("-")
                attr = key[1:] if descending else key

                def sort_key(model: JsonApiBaseModel, attr: str = attr) -> tuple[bool, t.Any]:
                    value = model.resolve_attr(attr)
                    return value is not None, value

                result.sort(key=sort_key, reverse=descending)
        except FilterError as e:
            raise BadRequestError(str(e)) from e
        except TypeError as e:
            raise BadRequestError(f"Cannot sort on {self.sort}: {e}") from e
        return result

    def select(self, values: t.Iterable[JsonApiBaseModel]) -> list[JsonApiBaseModel]:
        """Returns the values matching the filters, sorted as defined by the sort parameter."""
        return self.sort_values(v for v in values if self.match(v))

    @staticmethod
    def no_content() -> tuple[str, int]:
        """Returns an empty 204 No Content response, as a view result."""
        return "", HTTPStatus.NO_CONTENT

    def one(self, value: JsonApiBaseModel | Resource | dict | None) -> SingleResourceTopLevel:
        """Returns the document of a single resource, raising NotFoundError (404) if the value is None.

        :param value: The resource, as a model, a resource or a dict with its type, id and attributes.
        """
        if value is None:
            raise NotFoundError()

        self._check_include([value])
        included: list[Resource] = []
        meta = {"count": 1}
        if isinstance(value, JsonApiBaseModel):
            data = value.as_resource(included, self)
        elif isinstance(value, Resource):
            data = value
        else:
            attributes = {k: v for k, v in value.items() if k not in ("id", "type")}
            data = Resource(id=value.get("id", ""), type=value.get("type", ""), attributes=attributes)
        res = SingleResourceTopLevel(data=data, included=included or None, meta=meta)
        if not self.flatten:
            return res

        (flat_data,), included = self._flattened([data], res, [value])
        return SingleResourceTopLevel(data=flat_data, included=included or None, meta=meta)

    def created(
        self, value: JsonApiBaseModel | Resource | dict, *, location: str | None = None
    ) -> tuple[SingleResourceTopLevel, int, dict[str, str]]:
        """Returns the created resource with the 201 Created status, as a view result.

        :param value: The created resource.
        :param location: The URL of the created resource for the Location header, its 'self' link if not given.
        """
        res = self.one(value)
        if location is None and res.data and res.data.links:
            self_link = res.data.links.get("self")
            if self_link is not None:
                location = self_link.href if isinstance(self_link, Link) else str(self_link)
        headers = {"Location": location} if location else {}
        return res, HTTPStatus.CREATED, headers

    def one_or_none(self, value: JsonApiBaseModel | Resource | dict | None) -> SingleResourceTopLevel:
        """Returns the document of a single resource, with null data if the value is None."""
        if value is None:
            return SingleResourceTopLevel.empty()

        return self.one(value)

    def paginate(
        self,
        values: t.Sequence[Resource | JsonApiBaseModel],
        *,
        full_list: bool = True,
        total: int | None = None,
    ) -> MultiResourcesTopLevel:
        """Returns the document of a page of resources, with the pagination in its meta.

        :param values: The resources, all of them if full_list, or only the requested page otherwise.
        :param full_list: If True, the page is sliced from the values; otherwise the values are the page.
        :param total: The total number of resources, if not a full list.
        """
        self._check_include(values)
        included: list[Resource] = []
        start = (self.pagination.number - 1) * self.pagination.size
        end = start + self.pagination.size
        if full_list:
            data = values[start:end]
            has_next = end < len(values)
            total = len(values)
        else:
            if self.pagination.size < len(values):
                raise ServerError("The pagination size was not respected.")
            data = values
            if total is not None:
                has_next = total > self.pagination.size * self.pagination.number
            else:
                has_next = self.pagination.size == len(values)

        meta: dict[str, t.Any] = {
            "pagination": {
                "page": self.pagination.number,
                "per_page": self.pagination.size,
                "has_next": has_next,
                "has_prev": self.pagination.number > 1,
            },
        }
        if total is not None:
            meta["count"] = total

        resources: list[Resource] = [d if isinstance(d, Resource) else d.as_resource(included, self) for d in data]
        res = MultiResourcesTopLevel(data=resources, included=included or None, meta=meta)
        if not self.flatten:
            return res

        flat_data, included = self._flattened(resources, res, data)
        return MultiResourcesTopLevel(data=flat_data, included=included or None, meta=meta)

    @staticmethod
    def error(code: int, title: str, detail: str) -> tuple[TopLevel, int]:
        """Returns an error document with its status, as a view result."""
        return (
            TopLevel(errors=[Error(id=str(code), title=title, detail=detail, status=str(code), code=str(code))]),
            code,
        )

    @staticmethod
    def not_found(detail: str | None = None) -> tuple[TopLevel, int]:
        """Returns the 404 Not Found error document, as a view result."""
        error = NotFoundError(detail)
        return JsonApiQueryModel.error(error.status, error.title, error.detail)

    @model_validator(mode="before")
    def _parse_query_args(cls, data: dict) -> dict:
        """Parses the filter, fields, flattenPaths and page[...] query parameters into the model fields."""
        filters = []
        fields = {}
        for arg, value in data.items():
            if arg == "filter":
                if isinstance(value, str):
                    filters.append(cls._parse_filter(value))
                elif isinstance(value, list):
                    filters += [cls._parse_filter(v) for v in value]
            elif arg.startswith("filter["):
                filters.append(cls._parse_filter(value))

            elif arg == "fields":
                if isinstance(value, dict):
                    fields.update(value)
                else:
                    msg = f"Wrong fields parameters: must be defined as fields[<type>]=<field1>,<field2>,...{arg}"
                    raise UnprocessableEntityError(msg)
            elif arg.startswith("fields["):
                groups = FIELDS_REGEXP.match(arg)
                if groups:
                    fields[groups[1]] = set(value.split(","))
                else:
                    msg = f"Wrong fields parameters: {arg}"
                    raise UnprocessableEntityError(msg)

        if filters:
            data["filters"] = filters
        if fields:
            data["fields"] = fields

        if FLATTEN_PARAMETER in data:
            if "flatten" in data:
                raise BadRequestError(f"Wrong flatten parameters: use only {FLATTEN_PARAMETER}, flatten is deprecated")
            data["flatten"] = data.pop(FLATTEN_PARAMETER)
        elif "flatten" in data and "flatten" in (get_query_args() or {}):
            msg = f"The flatten query parameter is deprecated, use {FLATTEN_PARAMETER} instead"
            warnings.warn(msg, DeprecationWarning, stacklevel=2)

        # Pagination defined as page[number] and page[size] query arguments, or in the request if built manually
        if "pagination" not in data:
            args: t.Mapping[str, t.Any] = data if "page[number]" in data or "page[size]" in data else {}
            if not args:
                args = get_query_args() or {}
            pagination = {}
            for key, arg in (("number", "page[number]"), ("size", "page[size]")):
                if args.get(arg):
                    pagination[key] = args[arg]
            if pagination:
                data["pagination"] = pagination

        return data

    @field_validator("include", mode="before")
    @classmethod
    def parse_include(cls, include: str | t.Iterable[str] | None) -> set[str]:
        """Returns the include paths, given as a comma separated string or a list of them (repeated parameter)."""
        if not include:
            return set()
        items = [include] if isinstance(include, str) else include
        return {v.strip() for item in items for v in item.split(",") if v.strip()}

    @model_validator(mode="after")
    def _include_flatten(self) -> JsonApiQueryModel:
        """Adds the flattened relationships to the include set, as flattening needs the included resources."""
        self.include.update(self.flatten_paths)
        return self

    @property
    def flatten_paths(self) -> set[str]:
        """Returns the relationship paths defined in flatten, with all their prefixes.

        'order.lines.product|page?' gives 'order', 'order.lines', 'order.lines.product' and 'order.lines.page'.
        """
        paths: set[str] = set()
        if not self.flatten:
            return paths
        for pattern in self.flatten.split(","):
            *firsts, lasts = [p.strip() for p in pattern.split(".")]
            path = ""
            for rel in firsts:
                path = f"{path}.{rel.rstrip('?')}" if path else rel.rstrip("?")
                paths.add(path)
            for rel in lasts.split("|"):
                rel = rel.strip().rstrip("?")
                if rel:
                    paths.add(f"{path}.{rel}" if path else rel)
        return paths

    def _check_include(self, values: t.Iterable[t.Any]) -> None:
        """Raises BadRequestError if an include path is not a relationship path of the models, as the specification
        requires.

        The paths added by flatten are not checked, as flatten has its own optional relationships.
        """
        include = self.include - self.flatten_paths
        if not include:
            return
        for cls in {type(v) for v in values if isinstance(v, JsonApiBaseModel)}:
            for path in include:
                if not cls.has_relationship_path(path):
                    msg = f"Wrong include parameter: {path} is not a relationship of {cls.jsonapi_type}"
                    raise BadRequestError(msg)

    def _flat_resource(self, res: Resource, flat: dict) -> Resource:
        """Returns the flattened resource, keeping the relationships not merged in the attributes."""
        flattened = {p.split(".")[0] for p in self.flatten_paths}
        relationships = {k: v for k, v in (res.relationships or {}).items() if k not in flattened}
        return Resource(
            type=flat.pop("type"),
            id=flat.pop("id"),
            attributes=flat,
            relationships=relationships or None,
            links=res.links,
            meta=res.meta,
        )

    def _flattened(
        self, resources: list[Resource], document: TopLevel, values: t.Iterable[t.Any]
    ) -> tuple[list[Resource], list[Resource]]:
        """Returns the flattened resources and the included resources not merged in them.

        Raises BadRequestError (400) if a flattened relationship is missing.

        :param resources: The primary resources of the document.
        :param document: The document with the included resources to merge.
        :param values: The values the resources were built from, to rebuild the included resources.
        """
        try:
            flat_list = flatten_resource(resources, toplevel=document, pattern=self.flatten)
        except AttributeError as e:
            raise BadRequestError(f"Wrong {FLATTEN_PARAMETER} parameter: {e}") from e
        flat_data = [self._flat_resource(r, d) for r, d in zip(resources, flat_list, strict=True)]
        return flat_data, self._unflattened_included(values)

    def _unflattened_included(self, values: t.Iterable[t.Any]) -> list[Resource]:
        """Returns the included resources without the flattened ones, already merged in the attributes."""
        flatten_paths = self.flatten_paths
        include = {i for i in self.include if not any(i == p or i.startswith(f"{p}.") for p in flatten_paths)}
        included: list[Resource] = []
        if include:
            query = self.model_copy(update={"include": include, "flatten": None})
            for value in values:
                if isinstance(value, JsonApiBaseModel):
                    value.as_resource(included, query)
        return included

    @property
    def query_pagination(self) -> JsonApiPagination:
        """Deprecated, use pagination."""
        warnings.warn(
            "query_pagination is deprecated, use simply 'query.pagination' instead", DeprecationWarning, stacklevel=2
        )
        return self.pagination

    @classmethod
    def _parse_filter(cls, filter: str, depth: int = 0) -> JsonApiQueryFilter:
        """Parses a filter expression, raising UnprocessableEntityError (422) on a syntax error."""
        if depth > MAX_FILTER_DEPTH:
            raise UnprocessableEntityError(f"Wrong filter parameters: more than {MAX_FILTER_DEPTH} nested operators")
        if reg := COMPILED_FILTER_REGEXP.match(filter):
            oper = reg.group("oper")
            if oper:
                value = cls._parse_value(reg)
                other = reg.group("other_attr")
                if other in KEYWORD_VALUES:
                    value, other = KEYWORD_VALUES[other], None
                return JsonApiQueryFilter(oper=Oper(oper), attr=reg.group("attr"), value=value, other_attr=other)
            oper = reg.group("list_oper")
            if oper:
                values = _split_arguments(reg.group("values"))
                return JsonApiQueryFilter(oper=Oper(oper), attr=reg.group("list_attr"), value=values)

        if reg := COMPILED_LOGICAL_REGEXP.match(filter):
            oper = Oper(reg.group("oper"))
            args = _split_arguments(reg.group("args"))
            if args is not None:
                if oper == Oper.NOT and len(args) == 1:
                    return JsonApiQueryFilter(oper=oper, subfilter=cls._parse_filter(args[0], depth + 1))
                if oper in (Oper.OR, Oper.AND) and len(args) >= 2:
                    subfilters = tuple(cls._parse_filter(arg, depth + 1) for arg in args)
                    return JsonApiQueryFilter(oper=oper, subfilter=subfilters)
                if oper == Oper.HAS and len(args) in (1, 2) and COMPILED_IDENTIFIER_REGEXP.fullmatch(args[0]):
                    subfilter = cls._parse_filter(args[1], depth + 1) if len(args) == 2 else None
                    return JsonApiQueryFilter(oper=oper, attr=args[0], subfilter=subfilter)
        msg = f"Wrong filter parameters: {filter}"
        raise UnprocessableEntityError(msg)

    @classmethod
    def _parse_value(cls, reg: re.Match) -> str | int | float | None:
        """Returns the value of a comparison: a number, an unquoted string, or None for another attribute."""
        numeric = reg.group("numeric")
        if numeric:
            value = _to_numeric(numeric)
        else:
            value = reg.group("value")
            if value:
                value = value[1:-1].replace("''", "'")

        return value


def _is_sequence_field(model: type[BaseModel], name: str) -> bool:
    """Checks if a field of the model is a list or a set, possibly optional, to collect a repeated parameter."""
    field = model.model_fields.get(name)
    if field is None:
        return False
    annotations = t.get_args(field.annotation) if t.get_origin(field.annotation) in UNION_TYPES else [field.annotation]
    return any(t.get_origin(a) in (list, set, frozenset, tuple) or a in (list, set) for a in annotations)


def _split_arguments(args: str) -> list[str] | None:
    """Splits the arguments on top level commas, ignoring commas in nested parenthesis or quoted strings.

    Returns None if the parenthesis are unbalanced or a string is not closed.
    """
    parts: list[str] = []
    depth = 0
    in_quote = False
    start = 0
    for i, c in enumerate(args):
        if c == "'":
            # A doubled quote inside a string toggles twice, so it is kept as is
            in_quote = not in_quote
        elif in_quote:
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                return None
        elif c == "," and depth == 0:
            parts.append(args[start:i].strip())
            start = i + 1
    if depth != 0 or in_quote:
        return None
    parts.append(args[start:].strip())
    return parts


def _to_string_or_numeric(value: str) -> str | int | float:
    """Converts a quoted string, with its doubled quotes, or a numeric literal."""
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    return _to_numeric(value)


def _to_numeric(value: str) -> int | float:
    """Converts a numeric literal, a decimal point or an exponent giving a float: 1.5, 1e5."""
    try:
        return int(value)
    except ValueError:
        return float(value)
