import pytest

from japyd import JsonApiQueryModel, UnprocessableEntityError
from japyd.dotnet import JsonApiQueryFilter, Oper


def parse(query_filter: str) -> JsonApiQueryFilter:
    """Returns the single filter parsed from the filter query parameter."""
    filters = JsonApiQueryModel.model_validate({"filter": query_filter}).filters
    assert len(filters) == 1
    return filters[0]


class TestFilter:
    def test_parse(self):
        filter = parse("equals(name,'Brian O''Connor')")
        assert filter.attr == "name"
        assert filter.oper == Oper.EQUALS
        assert filter.value == "Brian O'Connor"
        assert filter.other_attr is None

        filter = parse("equals(attr1,null)")
        assert filter.attr == "attr1"
        assert filter.oper == Oper.EQUALS
        assert filter.value is None
        assert filter.other_attr is None

        filter = parse("lessThan(price,'10')")
        assert filter.attr == "price"
        assert filter.oper == Oper.LESS_THAN
        assert filter.value == "10"
        assert filter.other_attr is None

        filter = parse("lessOrEqual(attr1,attr2)")
        assert filter.attr == "attr1"
        assert filter.oper == Oper.LESS_OR_EQUAL
        assert filter.value is None
        assert filter.other_attr == "attr2"

    def test_parse_spaces(self):
        filter = parse(" equals (name,'Brian O''Connor')")
        assert filter.attr == "name"
        assert filter.oper == Oper.EQUALS
        assert filter.value == "Brian O'Connor"
        assert filter.other_attr is None

        filter = parse("equals(attr1,null) ")
        assert filter.attr == "attr1"
        assert filter.oper == Oper.EQUALS
        assert filter.value is None
        assert filter.other_attr is None

        filter = parse("lessThan( price , '10' )")
        assert filter.attr == "price"
        assert filter.oper == Oper.LESS_THAN
        assert filter.value == "10"
        assert filter.other_attr is None

    def test_parse_values(self):
        filter = parse("equals(attr1,null)")
        assert filter.value is None

        filter = parse("equals(attr1,'null')")
        assert filter.value == "null"

        filter = parse("equals(attr1,0)")
        assert filter.value == 0

        filter = parse("equals(attr1,0.0)")
        assert isinstance(filter.value, float)
        assert filter.value == 0.0

        filter = parse("equals(attr1.attr2,0.0)")
        assert isinstance(filter.value, float)
        assert filter.value == 0.0

    def test_parse_not(self):
        filter = parse("not(equals(attr1,null) )")
        assert filter.oper == Oper.NOT
        assert filter.subfilter.attr == "attr1"
        assert filter.subfilter.oper == Oper.EQUALS
        assert filter.subfilter.value is None

    def test_parse_any(self):
        filter = parse("any(attr1, 'test')")
        assert filter.oper == Oper.ANY
        assert filter.attr == "attr1"
        assert filter.value == ["test"]

        filter = parse("any(attr1, 'test', 'other')")
        assert filter.oper == Oper.ANY
        assert filter.attr == "attr1"
        assert filter.value == ["test", "other"]

    def test_parse_string_operators(self):
        filter = parse("contains(name,'Brian')")
        assert filter.oper == Oper.CONTAINS
        assert filter.attr == "name"
        assert filter.value == "Brian"

        filter = parse("startsWith(name,'Brian')")
        assert filter.oper == Oper.STARTS_WITH
        assert filter.attr == "name"
        assert filter.value == "Brian"

        filter = parse("endsWith(name,'Connor')")
        assert filter.oper == Oper.ENDS_WITH
        assert filter.attr == "name"
        assert filter.value == "Connor"

    def test_parse_string_operators_ignore_case(self):
        filter = parse("containsIgnoreCase(name,'brian')")
        assert filter.oper == Oper.CONTAINS_IGNORE_CASE
        assert filter.attr == "name"
        assert filter.value == "brian"

        filter = parse("startsWithIgnoreCase(name,'BRIAN')")
        assert filter.oper == Oper.STARTS_WITH_IGNORE_CASE
        assert filter.attr == "name"
        assert filter.value == "BRIAN"

        filter = parse("endsWithIgnoreCase(name,'CONNOR')")
        assert filter.oper == Oper.ENDS_WITH_IGNORE_CASE
        assert filter.attr == "name"
        assert filter.value == "CONNOR"

    def test_parse_or(self):
        query_filter = "or(equals(name,'Brian O''Connor, Jr'), equals(attr1,null) )"
        query = JsonApiQueryModel.model_validate({"filter": query_filter})
        assert len(query.filters) == 1
        filter = next(iter(query.filters))
        assert filter.oper == Oper.OR
        assert len(filter.subfilter) == 2
        assert filter.subfilter[0].oper == Oper.EQUALS
        assert filter.subfilter[0].attr == "name"
        assert filter.subfilter[0].value == "Brian O'Connor, Jr"
        assert filter.subfilter[1].attr == "attr1"
        assert filter.subfilter[1].value is None

    def test_parse_and(self):
        query_filter = "and(equals(a,'1'),greaterThan(b,2),startsWith(c,'x'))"
        filter = JsonApiQueryModel.model_validate({"filter": query_filter}).filters[0]
        assert filter.oper == Oper.AND
        assert [f.oper for f in filter.subfilter] == [Oper.EQUALS, Oper.GREATER_THAN, Oper.STARTS_WITH]
        assert [f.value for f in filter.subfilter] == ["1", 2, "x"]

    def test_parse_nested_logical(self):
        query_filter = "and(equals(a,'1'),or(equals(b,'2'),not(equals(c,'3'))))"
        filter = JsonApiQueryModel.model_validate({"filter": query_filter}).filters[0]
        assert filter.oper == Oper.AND
        first, second = filter.subfilter
        assert first.attr == "a"
        assert second.oper == Oper.OR
        assert second.subfilter[0].attr == "b"
        assert second.subfilter[1].oper == Oper.NOT
        assert second.subfilter[1].subfilter.attr == "c"

    @pytest.mark.parametrize(
        "query_filter",
        [
            "and(equals(a,'1'))",  # and requires at least two filters
            "or(equals(a,'1'),)",
            "not(equals(a,'1'),equals(b,'2'))",  # not takes exactly one filter
            "and(equals(a,'1'),equals(b,'2')",
            "and(equals(a,'1')),equals(b,'2'))",
            "and(equals(a,'1),equals(b,'2'))",
            "not(equals(a,'1')) trailing",
        ],
    )
    def test_parse_wrong_logical(self, query_filter):
        with pytest.raises(UnprocessableEntityError):
            JsonApiQueryModel.model_validate({"filter": query_filter})

    def test_parse_special_characters(self):
        filter = JsonApiQueryModel.model_validate({"filter": "equals(tenant_data.gmp+,true)"}).filters[0]
        assert filter.attr == "tenant_data.gmp+"
        assert filter.value is True
        assert filter.other_attr is None

        filter = JsonApiQueryModel.model_validate({"filter": "equals(a,false)"}).filters[0]
        assert filter.value is False

        filter = JsonApiQueryModel.model_validate({"filter": "equals(a,5x)"}).filters[0]
        assert filter.value is None
        assert filter.other_attr == "5x"

    def test_parse_quoted_values(self):
        filter = JsonApiQueryModel.model_validate({"filter": "equals(a,'''quoted''')"}).filters[0]
        assert filter.value == "'quoted'"

        filter = JsonApiQueryModel.model_validate({"filter": "any(a,'x,y','O''Connor',3)"}).filters[0]
        assert filter.value == ["x,y", "O'Connor", 3]

    @pytest.mark.parametrize(
        "query_filter, value",
        [("equals(a,1e5)", 1e5), ("equals(a,-2E-3)", -2e-3), ("equals(a,-12)", -12), ("any(a,1e2,3)", [100.0, 3])],
    )
    def test_parse_numbers(self, query_filter, value):
        assert JsonApiQueryModel.model_validate({"filter": query_filter}).filters[0].value == value

    def test_parse_too_nested(self):
        JsonApiQueryModel.model_validate({"filter": "not(" * 30 + "equals(a,1)" + ")" * 30})
        with pytest.raises(UnprocessableEntityError):
            JsonApiQueryModel.model_validate({"filter": "not(" * 2000 + "equals(a,1)" + ")" * 2000})
