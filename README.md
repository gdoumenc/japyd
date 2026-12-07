# japyd

> *JSON:API, Pydantically simple.*

[![Tests](https://github.com/gdoumenc/japyd/actions/workflows/tests.yml/badge.svg)](https://github.com/gdoumenc/japyd/actions/workflows/tests.yml)
[![Codecov](https://codecov.io/gh/gdoumenc/japyd/branch/main/graph/badge.svg)](https://codecov.io/gh/gdoumenc/japyd)
[![PyPI](https://img.shields.io/pypi/v/japyd)](https://pypi.org/project/japyd/)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/gdoumenc/japyd/refs/heads/main/pyproject.toml)](https://pypi.org/project/japyd/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**japyd** turns your Pydantic models into a [JSON:API](https://jsonapi.org/) server, with **Flask** or **FastAPI**.
Return your models from your views: relationships, included resources, filtering, sorting, sparse fieldsets,
pagination and errors follow the specification, with no serializer, schema or filter parser to write.

```http
GET /books?filter=and(greaterThan(published,'1950-01-01'),equals(author.name,'Frank Herbert'))&sort=-price&include=author
```

```python
return query.paginate(query.select(BOOKS))  # this line answers the request above
```

## Contents

- [Features](#features)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Writing endpoints](#writing-endpoints)
- [Models](#models)
- [Query parameters](#query-parameters)
- [Filtering](#filtering)
- [Errors](#errors)
- [Flask and FastAPI](#flask-and-fastapi)
- [Using a database](#using-a-database)
- [Testing and reading documents](#testing-and-reading-documents)
- [Upgrading from 1.x](#upgrading-from-1x)
- [For AI agents](#for-ai-agents)

## Features

- **Your Pydantic models are the API.** A field holding another model becomes a relationship, any other field is an
  attribute.
- **A real query language.** Filters use the [JsonApiDotNetCore](https://www.jsonapi.net/usage/reading/filtering.html)
  syntax: `and`, `or`, `not`, `has`, comparisons, string matching, dotted paths through relationships and JSON fields.
- **Spec compliant by default.** `include`, `fields`, `sort`, `page`, error documents, `201 Created` with `Location`,
  media type negotiation (`415`, `406`).
- **Flask or FastAPI.** The same models and views on both, returning the same documents, statuses and errors.
- **Small and typed.** A framework independent core on Pydantic 2, fully type hinted.

## Installation

```bash
pip install 'japyd[flask]'      # with Flask
pip install 'japyd[fastapi]'    # with FastAPI
```

| Install | Gives |
| --- | --- |
| `japyd[flask]` | the Flask integration, with [Flask-Pydantic](https://github.com/pallets-eco/flask-pydantic) |
| `japyd[fastapi]` | the FastAPI integration |
| `japyd[client]` | `JapydClient`, a minimal JSON:API HTTP client, with requests |
| `japyd` | the framework independent core: models, query parsing, filtering, documents |

Supported: Python 3.11 to 3.14, Pydantic 2, Flask 2.3+ with Flask-Pydantic 0.13.1+, FastAPI 0.115+.

## Quick start

Declare the resources as Pydantic models, in `models.py`:

```python
from datetime import date
from typing import ClassVar

from japyd import JsonApiBaseModel


class Author(JsonApiBaseModel):
    jsonapi_type: ClassVar[str] = "author"
    id: str
    name: str


class Book(JsonApiBaseModel):
    jsonapi_type: ClassVar[str] = "book"
    id: str
    title: str
    published: date
    price: float
    author: Author  # a model field becomes a relationship


tolkien = Author(id="1", name="J.R.R. Tolkien")
herbert = Author(id="2", name="Frank Herbert")
BOOKS = [
    Book(id="1", title="The Hobbit", published=date(1937, 9, 21), price=9.5, author=tolkien),
    Book(id="2", title="The Lord of the Rings", published=date(1954, 7, 29), price=25.0, author=tolkien),
    Book(id="3", title="Dune", published=date(1965, 8, 1), price=12.0, author=herbert),
]
```

Then write the views in `app.py`, with Flask:

```python
from flask import Flask
from flask_pydantic import validate

from japyd import JsonApiQueryModel
from japyd.flask import JsonApiApp

from models import BOOKS

app = Flask(__name__)
JsonApiApp(app)  # JSON:API errors and content type


@app.get("/books")
@validate(exclude_none=True)
def list_books(query: JsonApiQueryModel):
    return query.paginate(query.select(BOOKS))  # filter, sort, paginate


@app.get("/books/<book_id>")
@validate(exclude_none=True)
def get_book(book_id: str, query: JsonApiQueryModel):
    return query.one(next((b for b in BOOKS if b.id == book_id), None))  # 404 if None
```

or with FastAPI:

```python
from fastapi import FastAPI

from japyd.fastapi import JsonApiApp, JsonApiQuery

from models import BOOKS

app = FastAPI()
JsonApiApp(app)  # before the routes: JSON:API routes, errors and content type


@app.get("/books")
def list_books(query: JsonApiQuery):
    return query.paginate(query.select(BOOKS))  # filter, sort, paginate


@app.get("/books/{book_id}")
def get_book(book_id: str, query: JsonApiQuery):
    return query.one(next((b for b in BOOKS if b.id == book_id), None))  # 404 if None
```

Run it with `flask --app app run` or `fastapi dev app.py`, and query it:

```bash
curl "http://localhost:5000/books/1?include=author"    # port 8000 with FastAPI
```

```json
{
  "data": {
    "type": "book",
    "id": "1",
    "attributes": { "title": "The Hobbit", "published": "1937-09-21", "price": 9.5 },
    "relationships": { "author": { "data": { "type": "author", "id": "1" } } }
  },
  "meta": { "count": 1 },
  "included": [
    { "type": "author", "id": "1", "attributes": { "name": "J.R.R. Tolkien" } }
  ]
}
```

Now try:

| Request | Result |
| --- | --- |
| `/books?filter=greaterThan(published,'1950-01-01')` | books published after 1950, the string is compared as a `date` |
| `/books?filter=equals(author.name,'Frank Herbert')` | filtering through a relationship |
| `/books?filter=or(startsWith(title,'The'),lessThan(price,10))` | logical composition |
| `/books?sort=-price` | most expensive first |
| `/books?fields[book]=title,price` | only these attributes |
| `/books?page[size]=2` | first page of 2, `has_next` and the total `count` in `meta` |
| `/books?flattenPaths=author` | the author merged into the book attributes (japyd extension) |
| `/books?filter=equals(titl,'Dune')` | `400` error: `Unknown attribute titl` |
| `/books?filter=equals(title,Dune` | `422` error: wrong filter syntax |
| `/books?include=price` | `400` error: `price` is not a relationship |
| `/books/42` | `404` error |

## Writing endpoints

The query model, `JsonApiQueryModel`, is parsed from the query string and builds the response:

| Endpoint | Return | Status |
| --- | --- | --- |
| `GET /books` | `query.paginate(query.select(books))` | `200`, `data: []` when empty |
| `GET /books/1` | `query.one(book)` | `200`, `404` if `book` is `None` |
| `GET /books/1/author` (to-one) | `query.one_or_none(book.author)` | `200`, `data: null` if `None` |
| `POST /books` | `query.created(book, location=...)` | `201` with the `Location` header |
| `PATCH /books/1` | `query.one(book)`, or `query.no_content()` if the server changed nothing else | `200` or `204` |
| `DELETE /books/1` | `query.no_content()` | `204` |
| Custom error | `TopLevel.error(code=409, title="Conflict", detail="...")` | the given code |

A complete resource, with FastAPI (see [Flask and FastAPI](#flask-and-fastapi) for the Flask version):

```python
from japyd import NotFoundError, SingleBodyModel

from models import BOOKS, Book, herbert, tolkien

AUTHORS = {author.id: author for author in (tolkien, herbert)}


def find_book(book_id: str) -> Book:
    book = next((b for b in BOOKS if b.id == book_id), None)
    if book is None:
        raise NotFoundError(f"No book {book_id}")  # a 404 error document
    return book


@app.get("/books")
def list_books(query: JsonApiQuery):
    return query.paginate(query.select(BOOKS))


@app.get("/books/{book_id}")
def get_book(book_id: str, query: JsonApiQuery):
    return query.one(find_book(book_id))


@app.get("/books/{book_id}/author")
def get_book_author(book_id: str, query: JsonApiQuery):
    return query.one_or_none(find_book(book_id).author)


@app.post("/books", status_code=201)
def create_book(body: SingleBodyModel, query: JsonApiQuery):
    author_id = body.data.relationships["author"].data.id  # the author is given as a relationship
    book = Book(id=str(len(BOOKS) + 1), author=AUTHORS[author_id], **body.attributes)
    BOOKS.append(book)
    return query.created(book, location=f"/books/{book.id}")


@app.delete("/books/{book_id}")
def delete_book(book_id: str, query: JsonApiQuery):
    BOOKS.remove(find_book(book_id))
    return query.no_content()
```

Request bodies:

- `SingleBodyModel` and `MultiBodyModel` parse JSON:API request documents; `body.attributes` gives the attributes.
- `Model.from_resource(body.data)` validates the attributes into a model, and raises `ResourceTypeError` (`409`) if the
  resource type is not the model one: `author = Author.from_resource(body.data)`.
- A resource without `id` (a creation) has `id == ""` and may have a `lid`.
- `query.created` takes the `Location` from the resource `self` link when `location` is not given.

## Models

Subclass `JsonApiBaseModel`, set the `jsonapi_type` as a `ClassVar` and an `id` field:

```python
from typing import Annotated, ClassVar

from japyd import JsonApiBaseModel, ResourceIdentifier


class Order(JsonApiBaseModel):
    jsonapi_type: ClassVar[str] = "order"

    id: str
    status: str                                          # attribute
    data: dict                                           # attribute, filterable by key: equals(data.channel,'web')
    customer: Customer                                   # to-one relationship
    lines: list[Line]                                    # to-many relationship
    tenant: Tenant | ResourceIdentifier | None = None    # relationship, the resource may be not loaded
    items: Annotated[list[Item], "as_attribute"]         # kept as an attribute
```

- A related resource is added in `included` only when requested: `?include=customer,lines.product`.
- A relationship set to `None` stays a relationship: `data: null` for a to-one, `data: []` for a to-many.
- Override the `links` property to add resource links, and `jsonapi_id` to compute the id.

## Query parameters

| Parameter | Example | |
| --- | --- | --- |
| `include` | `include=author,comments.user` | related resources to add in `included` (may be repeated), `400` if not a relationship |
| `fields` | `fields[book]=title,price` | sparse fieldsets, per type |
| `filter` | `filter=equals(status,'open')` | see [Filtering](#filtering); several `filter` are combined with `and` |
| `sort` | `sort=-published,title` | `-` for descending, null values first |
| `page` | `page[number]=2&page[size]=10` | default size 20, values must be at least 1 |
| `flattenPaths` | `flattenPaths=author,lines.product\|page?` | japyd extension: merges relationships in the attributes |

A page gives its metadata in `meta`:

```json
{ "count": 3, "pagination": { "page": 1, "per_page": 2, "has_next": true, "has_prev": false } }
```

With `flattenPaths`, the flattened relationships need no `include`: they are included automatically and removed from
`included`, with their nested relationships, as they are already in the attributes. `|` flattens several relationships
at the same level, `?` makes one optional (skipped if the resource has no such relationship), on any segment:
`editor?.name`. A missing relationship that is not optional returns `400`.
In Python, the value is `query.flatten`. Its former name `flatten` still works with a `DeprecationWarning`.

## Filtering

| Operator | Example | Meaning |
| --- | --- | --- |
| `equals` | `equals(status,'open')`, `equals(comment,null)` | equality, `null` for a missing value |
| `lessThan`, `lessOrEqual`, `greaterThan`, `greaterOrEqual` | `greaterThan(price,10)` | ordering |
| `contains`, `startsWith`, `endsWith` | `startsWith(name,'Bri')` | string matching |
| `containsIgnoreCase`, `startsWithIgnoreCase`, `endsWithIgnoreCase` | `containsIgnoreCase(name,'bri')` | case insensitive (japyd extension) |
| `any` | `any(status,'open','closed')` | value is one of the list |
| `has` | `has(lines)`, `has(lines,greaterThan(quantity,5))` | to-many relationship is not empty, or has a matching item |
| `not`, `and`, `or` | `or(equals(a,1),not(equals(b,2)))` | logical composition, `and` / `or` take 2 or more filters |

Values:

- strings are quoted with `'`, a quote inside is doubled: `'O''Connor'`
- numbers (`12`, `-1.5`, `1e5`), `true`, `false` and `null` are unquoted
- an unquoted name is another attribute: `lessThan(quantity,stock)`
- a quoted value is converted to the attribute type for equality, `any` and ordering operators:
  `greaterThan(created,'2024-01-01')` on a date, `equals(price,'12.50')` on a `Decimal`

Attributes:

- a dotted path follows to-one relationships and dict (JSON) attributes: `equals(customer.country,'FR')`,
  `equals(tenant_data.gmp+,true)` (in a URL, `+` must be encoded as `%2B`)
- to-many relationships are filtered with `has`
- as in SQL, `null` never matches an ordering or string operator

A syntax error returns `422`, an unknown attribute or incompatible types return `400`. Filters are limited to 32
nested operators. Not supported yet: `count()`, `isType()` and filter scoping on relationships (`filter[lines]=...`).

## Errors

`JsonApiApp(app)` returns every error as a JSON:API error document:

```json
{ "errors": [{ "id": "404", "status": "404", "title": "Not Found", "detail": "No book 42" }] }
```

| Status | When |
| --- | --- |
| `400` | invalid body, query or path parameter (with its `source`), unknown filter attribute, wrong `include` or `flattenPaths` |
| `404` | `query.one(None)`, `NotFoundError`, unknown route |
| `406` | the `Accept` JSON:API media types all have unsupported parameters (`ext`...) |
| `409` | `ResourceTypeError`: a body resource of another type in `from_resource` |
| `415` | `Content-Type: application/vnd.api+json` with a parameter other than `profile` (`charset`, `ext`...) |
| `422` | filter or sort syntax error |
| `500` | unhandled exception: logged, with a generic message |

- Raise japyd errors from anywhere: `BadRequestError`, `NotFoundError`, `ConflictError`, `UnprocessableEntityError`,
  `ServerError`, or `JsonApiError(detail, status=429)` for another status.
- The HTTP exceptions of the framework (werkzeug or Starlette) keep their status, title and description.
- A validation error has a `source`: `{"pointer": "/data/attributes/name"}` in the body,
  `{"parameter": "page[size]"}` in the query.
- The message of an unhandled exception is exposed only in debug mode, or with
  `app.config["JSONAPI_EXPOSE_ERRORS"] = True` (Flask) or `JsonApiApp(app, expose_errors=True)` (FastAPI).
- The response content type is `application/vnd.api+json` when the client accepts it, `application/json` otherwise.

## Flask and FastAPI

The models, the query methods and the documents are the same. The differences:

| | Flask | FastAPI |
| --- | --- | --- |
| Extension | `from japyd.flask import JsonApiApp` | `from japyd.fastapi import JsonApiApp` |
| Setup | `JsonApiApp(app)` | `JsonApiApp(app)` before declaring the routes |
| View | `@validate(exclude_none=True)` from Flask-Pydantic | nothing |
| Query argument | `query: JsonApiQueryModel` | `query: JsonApiQuery` |
| Body argument | `body: SingleBodyModel` | `body: SingleBodyModel` |
| Router | Flask blueprints | `JsonApiRouter` instead of `APIRouter` |
| Expose errors | `app.config["JSONAPI_EXPOSE_ERRORS"] = True` | `JsonApiApp(app, expose_errors=True)` |

The `create_book` view of [Writing endpoints](#writing-endpoints) with Flask:

```python
from flask import url_for


@app.post("/books")
@validate(exclude_none=True)
def create_book(body: SingleBodyModel, query: JsonApiQueryModel):
    author_id = body.data.relationships["author"].data.id
    book = Book(id=str(len(BOOKS) + 1), author=AUTHORS[author_id], **body.attributes)
    BOOKS.append(book)
    return query.created(book, location=url_for("get_book", book_id=book.id))
```

With FastAPI, the routes declared after `JsonApiApp(app)` serialize the view results as Flask-Pydantic does: a toplevel
without its `None` members, or a tuple like `query.created(...)` or `TopLevel.error(...)`.

- The route `status_code` is the status of a returned toplevel: `@app.post("/books", status_code=201)`.
- Add `response_model=SingleResourceTopLevel` (or `MultiResourcesTopLevel`) to document the response in OpenAPI.
- A returned `Response` is kept as is, and the headers set on a `response: Response` parameter are kept.
- An application handler on `Exception` is used instead of the japyd `500` document. With Flask, an `Exception` handler
  registered before `JsonApiApp` is called, and its response is wrapped in an error document.

## Using a database

`query.select` filters and sorts models in memory. When the database does the work, read the parsed query:

| Attribute | Content |
| --- | --- |
| `query.filters` | the parsed filters: `oper`, `attr`, `value` or `other_attr`, and `subfilter` for `not`, `and`, `or`, `has` |
| `query.sort` | the sort parameter, like `-published,title` |
| `query.include` | the relationship paths to include |
| `query.get_fields("book")` | the fields requested for a type, `None` for all |
| `query.pagination.number`, `query.pagination.size` | the requested page |

Then give the page of rows and the total count to `paginate`:

```python
size, number = query.pagination.size, query.pagination.number
rows = db.fetch(limit=size, offset=(number - 1) * size)
return query.paginate(rows, full_list=False, total=db.count())
```

## Testing and reading documents

Parse a response with the document models to test an API:

```python
from japyd import TopLevel

top = TopLevel.model_validate(client.get("/books/1?include=author").json())   # .json with Flask
assert top.data.attributes["title"] == "The Hobbit"
assert top.included[0].attributes == {"name": "J.R.R. Tolkien"}
```

Read the relationships of a document, from a test, another service or `JapydClient` (`japyd[client]`):

```python
from japyd import JapydClient, extract_relationship, flatten_resource

top = TopLevel.model_validate(client.get("/books/3?include=author").json())

flatten_resource(top, pattern="author")
# {'type': 'book', 'id': '3', 'title': 'Dune', 'published': '1965-08-01', 'price': 12.0,
#  'author': {'type': 'author', 'id': '2', 'name': 'Frank Herbert'}}

extract_relationship(top, "author").attributes
# {'name': 'Frank Herbert'}

books = JapydClient("http://localhost:5000")("get", "/books", params={"sort": "-price"})
```

Relationship paths can be nested (`lines.product`), and an empty to-one relationship (`"data": null`) gives `None`.
A relationship given only by its `links` has `relationship.has_data == False`: extracting or flattening it raises
`AttributeError`, and an optional `?` flatten skips it.

## Upgrading from 1.x

japyd 2.0 supports FastAPI, and Flask became optional:

- Install `japyd[flask]` (and `japyd[client]` for `JapydClient`): `pip install japyd` no longer installs Flask.
- Import the extension from `japyd.flask`: `from japyd.flask import JsonApiApp`. `from japyd import JsonApiApp` still
  works with a `DeprecationWarning`.
- japyd raises its own `JsonApiError`s instead of the werkzeug exceptions: catch `BadRequestError` instead of
  `werkzeug.exceptions.BadRequest`, `UnprocessableEntityError` instead of `UnprocessableEntity`, and so on.
- `query.no_content()` returns a `("", 204)` view result instead of a Flask `Response`.
- A Flask-Pydantic validation error is a `400` JSON:API error document, as `JsonApiApp` sets
  `FLASK_PYDANTIC_VALIDATION_ERROR_RAISE` (unless your configuration sets it to `False`).
- A `JsonApiQueryModel` built in a view gets the `page[...]` parameters of the request only with `JsonApiApp`.

## For AI agents

japyd ships an [Agent Skill](src/japyd/skills/japyd/SKILL.md) with the rules to write japyd views (which response
for which endpoint, models, query parameters, errors). Install it in a project using japyd for Claude Code or any
agent supporting skills:

```bash
japyd-skill install          # in ./.claude/skills/japyd, for this project
japyd-skill install --user   # in ~/.claude/skills/japyd, for all your projects
japyd-skill install --dir .agents/skills   # in another skills directory
japyd-skill show             # print the skill
```

Run it again after upgrading japyd to update the skill; a skill you modified is only replaced with `--force`.
[`llms.txt`](llms.txt) gives a summary of the library for LLMs.

## Contributing

Contributions are welcome: issues, ideas, documentation and pull requests. See [CONTRIBUTING.md](CONTRIBUTING.md), then:

```bash
pdm install -G dev
pdm run tests   # ruff + mypy + pytest
```

## License

MIT
