"""Models and data shared by the Flask and FastAPI test applications."""

import typing as t
from typing import Annotated

from pydantic import AnyUrl, field_serializer

from japyd import JsonApiBaseModel, JsonApiBodyModel, JsonApiQueryModel, Link, SingleResourceTopLevel


class Item(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "item"

    id: str
    name: str
    rank: int | None = None


ITEMS = [Item(id=str(i), name=name, rank=i % 3 or None) for i, name in enumerate("dbeacf", start=1)]


class Author(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "author"

    id: str = ""
    name: str


class LinkedAuthor(Author):
    @property
    def links(self) -> dict[str, AnyUrl | Link | None] | None:
        return {"self": Link(href=f"http://localhost/authors/{self.id}")}


class Book(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "book"

    id: str
    title: str
    author: Author


class Product(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "product"

    id: str
    price: float


class Customer(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "customer"

    id: str
    products: list[Product] = []


class Order(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "order"

    id: str
    customer_id: str
    products: list[Product]
    items: Annotated[list[Product], "as_attribute"]  # This attribute will be an 'attribute' in JSON:API
    status: str
    customer: Customer | None = None
    others: list[Product] | None = None

    @field_serializer("items")
    def serialize_items(self, items):
        return [item.price for item in items]


def item(item_id: str) -> Item | None:
    return next((i for i in ITEMS if i.id == item_id), None)


def book(book_id: str) -> Book:
    return Book(id=book_id, title="Dune", author=Author(id="2", name="Frank Herbert"))


def order(order_id: str) -> Order:
    """An order with a product, and a customer with another product for the order 4."""
    product = Product(id="1", price=100.0)
    customer = Customer(id="123", products=[Product(id="2", price=50.0)]) if order_id == "4" else None
    return Order(
        id=order_id, customer_id="123", products=[product], items=[product], status="open", customer=customer
    )


class Example(JsonApiBaseModel):
    jsonapi_type: t.ClassVar[str] = "example"

    name: str = "Brian O'Connor"
    notice: int = 10

    @property
    def jsonapi_id(self) -> str:
        return "1"


class ExampleBodyModel(JsonApiBodyModel):
    """A body model with a typed data, not a JSON:API resource."""

    data: Example | None = None  # type: ignore[assignment]


def parsed(query: JsonApiQueryModel) -> dict:
    """The parsed query, as returned by the /query route."""
    return {
        "filters": [f.model_dump(mode="json", exclude_none=True) for f in query.filters],
        "include": sorted(query.include),
        "fields": {k: sorted(v) for k, v in query.fields.items()},
        "sort": query.sort,
        "pagination": query.pagination.model_dump(exclude_none=True),
        "flatten": query.flatten,
    }


def match_example(example: Example, query: JsonApiQueryModel) -> SingleResourceTopLevel:
    return query.one(example) if query.match(example) else SingleResourceTopLevel.empty()
