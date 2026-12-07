from fastapi import FastAPI

from japyd import JsonApiQueryModel, SingleBodyModel, TopLevel, UnprocessableEntityError
from japyd.fastapi import JsonApiApp, JsonApiQuery

from .models import ITEMS, Author, Example, ExampleBodyModel, LinkedAuthor, book, item, match_example, order, parsed

app = FastAPI()
jsonapi = JsonApiApp(app)


@app.get("/items")
def get_items(query: JsonApiQuery):
    return query.paginate(query.select(ITEMS))


@app.get("/items/{item_id}")
def get_item(item_id: str, query: JsonApiQuery):
    return query.one(item(item_id))


@app.get("/items/{item_id}/or_none")
async def get_item_or_none(item_id: str, query: JsonApiQuery):
    return query.one_or_none(item(item_id))


@app.post("/items")
def create_item(body: SingleBodyModel, query: JsonApiQuery):
    return query.one(body.data)


@app.delete("/items/{item_id}")
def delete_item(item_id: str, query: JsonApiQuery):
    return query.no_content()


@app.post("/authors")
def create_author(body: SingleBodyModel, query: JsonApiQuery):
    author = Author.from_resource(body.data)
    author.id = "42"
    return query.created(author, location=f"/authors/{author.id}")


@app.post("/linked_authors")
def create_linked_author(body: SingleBodyModel, query: JsonApiQuery):
    author = LinkedAuthor.from_resource(body.data)
    author.id = "43"
    return query.created(author)


@app.post("/unlocated_authors")
async def create_unlocated_author(body: SingleBodyModel, query: JsonApiQuery):
    author = Author.from_resource(body.data)
    author.id = "44"
    return query.created(author)


@app.get("/books/{book_id}")
def get_book(book_id: str, query: JsonApiQuery):
    return query.one(book(book_id))


@app.get("/orders/{order_id}")
def get_order(order_id: str, query: JsonApiQuery):
    return query.one_or_none(order(order_id))


@app.get("/errors/jsonapi")
def raise_jsonapi_error():
    raise UnprocessableEntityError("exception test")


@app.get("/errors/exception")
def raise_exception():
    raise NotImplementedError("abstract")


@app.get("/errors/toplevel")
def toplevel_error():
    return TopLevel.error(code=422, title="title", detail="detail")


@app.get("/errors/not_found")
def not_found():
    return JsonApiQueryModel.not_found("no item")


@app.get("/json")
def get_json():
    return {"data": None}


@app.get("/query")
def get_query(query: JsonApiQuery):
    return parsed(query)


@app.get("/examples")
def get_example(query: JsonApiQuery):
    return match_example(Example(), query)


@app.post("/examples")
def post_example(body: ExampleBodyModel, query: JsonApiQuery):
    return match_example(body.data or Example(), query)


@app.get("/pagination")
def get_pagination():
    # Built in the view, the query model gets the pagination from the request
    return {"size": JsonApiQueryModel().pagination.size}


@app.get("/plain")
def get_plain():
    return "error", 405


def expose_errors(value: bool) -> None:
    jsonapi.expose_errors = value
