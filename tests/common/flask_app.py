from flask import Flask
from flask_pydantic import validate

from japyd import JsonApiQueryModel, SingleBodyModel, TopLevel, UnprocessableEntityError
from japyd.flask import JsonApiApp

from .models import ITEMS, Author, LinkedAuthor, book, item, order

app = Flask(__name__)
jsonapi = JsonApiApp(app)


@app.get("/items")
@validate(exclude_none=True)
def get_items(query: JsonApiQueryModel):
    return query.paginate(query.select(ITEMS))


@app.get("/items/<item_id>")
@validate(exclude_none=True)
def get_item(item_id: str, query: JsonApiQueryModel):
    return query.one(item(item_id))


@app.get("/items/<item_id>/or_none")
@validate(exclude_none=True)
def get_item_or_none(item_id: str, query: JsonApiQueryModel):
    return query.one_or_none(item(item_id))


@app.post("/items")
@validate(exclude_none=True)
def create_item(body: SingleBodyModel, query: JsonApiQueryModel):
    return query.one(body.data)


@app.delete("/items/<item_id>")
@validate(exclude_none=True)
def delete_item(item_id: str, query: JsonApiQueryModel):
    return query.no_content()


@app.post("/authors")
@validate(exclude_none=True)
def create_author(body: SingleBodyModel, query: JsonApiQueryModel):
    author = Author.from_resource(body.data)
    author.id = "42"
    return query.created(author, location=f"/authors/{author.id}")


@app.post("/linked_authors")
@validate(exclude_none=True)
def create_linked_author(body: SingleBodyModel, query: JsonApiQueryModel):
    author = LinkedAuthor.from_resource(body.data)
    author.id = "43"
    return query.created(author)


@app.post("/unlocated_authors")
@validate(exclude_none=True)
def create_unlocated_author(body: SingleBodyModel, query: JsonApiQueryModel):
    author = Author.from_resource(body.data)
    author.id = "44"
    return query.created(author)


@app.get("/books/<book_id>")
@validate(exclude_none=True)
def get_book(book_id: str, query: JsonApiQueryModel):
    return query.one(book(book_id))


@app.get("/orders/<order_id>")
@validate(exclude_none=True)
def get_order(order_id: str, query: JsonApiQueryModel):
    return query.one_or_none(order(order_id))


@app.get("/errors/jsonapi")
def raise_jsonapi_error():
    raise UnprocessableEntityError("exception test")


@app.get("/errors/exception")
def raise_exception():
    raise NotImplementedError("abstract")


@app.get("/errors/toplevel")
@validate(exclude_none=True)
def toplevel_error():
    return TopLevel.error(code=422, title="title", detail="detail")


@app.get("/errors/not_found")
@validate(exclude_none=True)
def not_found():
    return JsonApiQueryModel.not_found("no item")


@app.get("/json")
def get_json():
    return {"data": None}


def expose_errors(value: bool) -> None:
    app.config["JSONAPI_EXPOSE_ERRORS"] = value
