import pytest
from pydantic import ValidationError
from sqlalchemy import func, inspect

from app.models import Product
from rapidkit import Repository
from rapidkit.tasks import Task


@pytest.fixture
async def seeded(database):
    async with database.transaction() as session:
        repository = Repository(Product, session)
        for name, price, stock in [
            ("Keyboard", 100, 10),
            ("Mouse", 200, 0),
            ("keyboard Pro", 300, 5),
            ("100%_sale", 400, 20),
        ]:
            await repository.add({"name": name, "price_cents": price, "stock": stock})
    return database


async def test_dictionary_create_get_update_delete(database):
    async with database.transaction() as session:
        repository = Repository(Product, session)
        product = await repository.add({"name": "A", "price_cents": "100", "stock": 3})
        assert product.id is not None and product.price_cents == 100
        assert await repository.get(product.id) is product
        assert await repository.get({"name": "A"}) is product
        assert await repository.update(product.id, {"stock": "7"}) == 1
        assert product.stock == 7
        assert await repository.delete({"id": product.id}) == 1
        assert inspect(product).deleted
        assert await repository.get(product.id) is None


@pytest.mark.parametrize(
    "filters,expected",
    [
        ({"stock": 10, "name": "Keyboard"}, [1]),
        ({"stock": 10, "name": "Mouse"}, []),
        ({"price_cents": {"op": ">=", "value": 300}}, [3, 4]),
        ({"name": {"value": "Mouse"}}, [2]),
        ({"stock": {"gte": 5, "lt": 20}}, [1, 3]),
        ({"price_cents": {"between": [200, 300]}}, [2, 3]),
        ({"id": {"in": [1, 3]}}, [1, 3]),
        ({"id": {"not_in": [1, 3]}}, [2, 4]),
        ({"id": {"in": []}}, []),
        ({"id": {"not_in": []}}, [1, 2, 3, 4]),
        ({"stock": {"ne": 0}}, [1, 3, 4]),
        ({"price_cents": {"gt": 300}}, [4]),
        ({"price_cents": {"lte": 200}}, [1, 2]),
        ({"or": {"stock": 0, "price_cents": 400}}, [2, 4]),
        ({"OR": [{"stock": 0}, {"price_cents": 400}]}, [2, 4]),
        ({"stock": {"gt": 0}, "or": [{"price_cents": 100}, {"name": "Mouse"}]}, [1]),
        (
            {
                "or": [
                    {"and": [{"stock": {">=": 5}}, {"price_cents": {"<=": 100}}]},
                    {"and": {"name": "Mouse", "stock": 0}},
                ]
            },
            [1, 2],
        ),
    ],
)
async def test_nested_filters_and_comparisons(seeded, filters, expected):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        assert [item.id for item in await repository.find(filters)] == expected
        assert await repository.count(filters) == len(expected)
        assert await repository.exists(filters) is bool(expected)


@pytest.mark.parametrize(
    "op,value,expected",
    [
        ("ilike", "%KEYBOARD%", [1, 3]),
        ("not_ilike", "%KEYBOARD%", [2, 4]),
        ("like", "%Mouse%", [2]),
        ("not_like", "%Mouse%", [1, 3, 4]),
        ("contains", "%_", [4]),
        ("icontains", "KEYBOARD", [1, 3]),
        ("startswith", "100%_", [4]),
        ("endswith", "%_sale", [4]),
    ],
)
async def test_text_operators_and_literal_wildcards(seeded, op, value, expected):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        # A decoy would match if % or _ were accidentally treated as wildcards.
        await repository.add({"name": "100XXsale", "price_cents": 1, "stock": 1})
        filters = {"name": {"op": op, "value": value}}
        rows = await repository.find(filters)
        expected_with_decoy = expected + ([5] if op in {"not_like", "not_ilike"} else [])
        assert [item.id for item in rows] == expected_with_decoy


async def test_null_conditions_json_equality_and_string_primary_keys(database):
    async with database.transaction() as session:
        repository = Repository(Task, session)
        await repository.add({"id": "first", "name": "task", "payload": {"nested": {"x": 1}}})
        await repository.add({"id": "second", "name": "task", "last_error": "failed"})
        assert (await repository.get("first")).id == "first"
        assert [item.id for item in await repository.find({"last_error": None})] == ["first"]
        assert [item.id for item in await repository.find({"last_error": {"ne": None}})] == [
            "second"
        ]
        assert await repository.count({"last_error": {"is_null": True}}) == 1
        assert await repository.count({"last_error": {"is_null": False}}) == 1
        assert await repository.count({"payload": {"eq": {"nested": {"x": 1}}}}) == 1
        assert await repository.update("first", {"payload": {"nested": {"x": 2}}}) == 1
        assert await repository.count({"payload": {"eq": {"nested": {"x": 2}}}}) == 1


async def test_filtered_pagination_sorting_and_zero_matches(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        filters = {"stock": {"gt": 0}}
        items, total = await repository.page(filters, limit=1, offset=1, order_by="-price_cents")
        assert total == 3 and [item.id for item in items] == [3]
        await repository.add({"name": "Another", "price_cents": 100, "stock": 10})
        assert [item.id for item in await repository.find({"stock": 10}, order_by="stock")] == [
            1,
            5,
        ]
        assert await repository.find_one({"name": "missing"}) is None
        assert await repository.update({"name": "missing"}, {"stock": 1}) == 0
        assert await repository.delete({"name": "missing"}) == 0


async def test_nested_bulk_mutations_synchronize_loaded_entities(seeded):
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        first = await repository.get(1)
        filters = {"or": [{"id": 1}, {"stock": 0}]}
        assert await repository.update(filters, {"name": "Changed"}) == 2
        assert first.name == "Changed"
        assert await repository.count({"name": "Changed"}) == 2
        assert await repository.delete({"and": [filters, {"id": 1}]}) == 1
        assert inspect(first).deleted
    async with seeded.session() as session:
        assert await Repository(Product, session).count() == 3


async def test_dictionary_mutations_do_not_commit(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        await repository.update(1, {"stock": 99})
        await repository.delete(2)
        await repository.add({"name": "Transient", "price_cents": 0, "stock": 0})
    async with seeded.session() as session:
        repository = Repository(Product, session)
        assert (await repository.get(1)).stock == 10
        assert await repository.get(2) is not None
        assert await repository.count() == 4


@pytest.mark.parametrize("target", [None, {}])
async def test_empty_mutations_need_explicit_allow_all(seeded, target):
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValueError, match="allow_all"):
            await repository.update(target, {"stock": 0})
        with pytest.raises(ValueError, match="allow_all"):
            await repository.delete(target)
        assert await repository.update(target, {"stock": 0}, allow_all=True) == 4
        assert await repository.delete(target, allow_all=True) == 4


@pytest.mark.parametrize(
    "filters",
    [
        [],
        {"unknown": 1},
        {"__table__": "products"},
        {"or": []},
        {"or": {}},
        {"and": [{}]},
        {"or": [1]},
        {"or": "bad"},
        {"stock": {}},
        {"stock": {"bad_op": 1}},
        {"stock": {"op": ">"}},
        {"stock": {"op": "=", "value": 1, "typo": 2}},
        {"stock": {"op": "DROP TABLE products", "value": 1}},
        {"stock": {"in": "1,2"}},
        {"stock": {"between": [1]}},
        {"name": {"contains": ["x"]}},
        {"name": {"is_null": "true"}},
    ],
)
async def test_invalid_filters_are_rejected(database, filters):
    async with database.session() as session:
        with pytest.raises(ValueError):
            await Repository(Product, session).find(filters)
        assert not session.in_transaction()


async def test_invalid_writes_are_rejected_before_sql(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValidationError):
            await repository.add({"name": "Missing fields"})
        with pytest.raises(ValueError, match="Unknown column"):
            await repository.add({"name": "A", "price_cents": 1, "stock": 1, "typo": 1})
        with pytest.raises(ValidationError):
            await repository.update(1, {"name": "x" * 121})
        with pytest.raises(ValueError, match="primary keys"):
            await repository.update(1, {"id": 99})
        with pytest.raises(ValueError, match="cannot be empty"):
            await repository.update(1, {})
        assert not session.in_transaction()


async def test_values_are_bound_and_custom_operators_are_local(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        assert await repository.find({"name": "' OR 1=1 --"}) == []
        custom = Repository(
            Product,
            session,
            operators={"length_gt": lambda column, value: func.length(column) > value},
        )
        assert await custom.count({"name": {"op": "length_gt", "value": 10}}) == 1
        with pytest.raises(ValueError, match="Unknown filter operator"):
            await repository.find({"name": {"length_gt": 10}})


async def test_backward_compatible_model_writes(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        product = await repository.add(Product(name="Legacy", price_cents=1, stock=1))
        assert await repository.delete(product) is None
        assert await repository.get(product.id) is None


async def test_filter_depth_limit_and_invalid_sort(database):
    filters = {"stock": 1}
    for _ in range(40):
        filters = {"and": [filters]}
    async with database.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValueError, match="32 levels"):
            await repository.find(filters)
        with pytest.raises(ValueError, match="Unknown column"):
            await repository.page(order_by="name; DROP TABLE products")
        assert not session.in_transaction()


async def test_add_many_returns_ordered_models_and_preserves_input(database):
    data = {"name": "First", "price_cents": "100", "stock": 1}
    model = Product(name="Second", price_cents=200, stock=2)
    async with database.transaction() as session:
        repository = Repository(Product, session)
        products = await repository.add_many([data, model])
        assert [product.name for product in products] == ["First", "Second"]
        assert all(product.id is not None for product in products)
        assert products[1] is model
        assert products[0].price_cents == 100
        assert "id" not in data and data["price_cents"] == "100"
    async with database.session() as session:
        assert await Repository(Product, session).count() == 2


async def test_add_many_validates_all_before_adding(database):
    async with database.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValidationError):
            await repository.add_many(
                [
                    {"name": "Valid", "price_cents": 100, "stock": 1},
                    {"name": "Missing fields"},
                ]
            )
        assert not session.new
        assert not session.in_transaction()


async def test_add_many_database_error_rolls_back_transaction(database):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        async with database.transaction() as session:
            await Repository(Product, session).add_many(
                [
                    {"id": 1, "name": "A", "price_cents": 100, "stock": 1},
                    {"id": 1, "name": "Duplicate PK", "price_cents": 100, "stock": 1},
                ]
            )
    async with database.session() as session:
        assert await Repository(Product, session).count() == 0


async def test_empty_batches_are_noops(database):
    async with database.session() as session:
        repository = Repository(Product, session)
        assert await repository.add_many([]) == []
        assert await repository.update_many([]) == 0
        assert await repository.update_many([], by="filters") == 0
        assert not session.in_transaction()


async def test_update_many_primary_keys_and_different_fields(seeded):
    data = [
        {"id": "1", "stock": "30"},
        {"id": 2, "name": "New Mouse", "price_cents": 500},
        {"id": 99999, "stock": 1},
    ]
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        first = await repository.get(1)
        second = await repository.get(2)
        assert await repository.update_many(data) == 2
        assert first.stock == 30
        assert second.name == "New Mouse" and second.price_cents == 500
        assert data[0] == {"id": "1", "stock": "30"}


async def test_update_many_string_primary_keys_and_json(database):
    async with database.transaction() as session:
        repository = Repository(Task, session)
        tasks = await repository.add_many([{"name": "A"}, {"name": "B"}])
        assert (
            await repository.update_many(
                [
                    {"id": tasks[0].id, "payload": {"nested": {"x": 1}}},
                    {"id": tasks[1].id, "name": "Changed"},
                ]
            )
            == 2
        )
        assert tasks[0].payload == {"nested": {"x": 1}}
        assert tasks[1].name == "Changed"


async def test_update_many_nested_filters_and_input_order(seeded):
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        assert (
            await repository.update_many(
                [
                    {"where": {"or": [{"id": 1}, {"stock": 0}]}, "data": {"stock": 8}},
                    {"where": {"stock": 8, "name": {"contains": "Mouse"}}, "data": {"stock": 9}},
                ],
                by="filters",
            )
            == 3
        )
        assert (await repository.get(1)).stock == 8
        assert (await repository.get(2)).stock == 9


async def test_repeated_primary_key_last_value_wins(seeded):
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        assert await repository.update_many([{"id": 1, "stock": 8}, {"id": 1, "stock": 9}]) == 2
        assert (await repository.get(1)).stock == 9


@pytest.mark.parametrize(
    "bad_item",
    [
        {"stock": 1},
        {"id": None, "stock": 1},
        {"id": 2},
        {"id": 2, "unknown": 1},
        {"id": 2, "name": "x" * 121},
        "bad",
    ],
)
async def test_update_many_validates_entire_batch_before_sql(seeded, bad_item):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValueError):
            await repository.update_many([{"id": 1, "stock": 999}, bad_item])
        assert not session.in_transaction()
        assert (await repository.get(1)).stock == 10


@pytest.mark.parametrize(
    "bad_item",
    [
        {"where": {}, "data": {"stock": 1}},
        {"where": {"or": []}, "data": {"stock": 1}},
        {"where": {"unknown": 1}, "data": {"stock": 1}},
        {"where": {"id": 2}, "data": {"id": 99}},
        {"where": 2, "data": {"stock": 1}},
        {"where": {"id": 2}, "data": {"stock": 1}, "typo": True},
    ],
)
async def test_conditional_batch_rejects_bad_or_unbounded_items(seeded, bad_item):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValueError):
            await repository.update_many(
                [
                    {"where": {"id": 1}, "data": {"stock": 999}},
                    bad_item,
                ],
                by="filters",
            )
        assert not session.in_transaction()
        assert (await repository.get(1)).stock == 10


async def test_conditional_batch_allows_explicit_all_rows(seeded):
    async with seeded.transaction() as session:
        repository = Repository(Product, session)
        assert (
            await repository.update_many(
                [
                    {"where": {}, "data": {"stock": 7}},
                ],
                by="filters",
                allow_all=True,
            )
            == 4
        )
        assert await repository.count({"stock": 7}) == 4


async def test_batch_updates_rollback_on_late_database_error(seeded):
    from sqlalchemy.exc import IntegrityError

    from app.models import Order

    async with seeded.transaction() as session:
        tasks = await Repository(Task, session).add_many([{"name": "A"}, {"name": "B"}])
        orders = await Repository(Order, session).add_many(
            [
                {"product_id": 1, "quantity": 1, "total_cents": 100, "task_id": tasks[0].id},
                {"product_id": 2, "quantity": 1, "total_cents": 200, "task_id": tasks[1].id},
            ]
        )
    with pytest.raises(IntegrityError):
        async with seeded.transaction() as session:
            await Repository(Order, session).update_many(
                [
                    {"id": orders[0].id, "quantity": 99},
                    {"id": orders[1].id, "product_id": 99999},
                ]
            )
    async with seeded.session() as session:
        repository = Repository(Order, session)
        assert (await repository.get(orders[0].id)).quantity == 1
        assert (await repository.get(orders[1].id)).product_id == 2


async def test_batch_methods_do_not_commit(seeded):
    async with seeded.session() as session:
        repository = Repository(Product, session)
        await repository.add_many([{"name": "Transient", "price_cents": 1, "stock": 1}])
        await repository.update_many([{"id": 1, "stock": 999}])
    async with seeded.session() as session:
        repository = Repository(Product, session)
        assert await repository.count() == 4
        assert (await repository.get(1)).stock == 10


@pytest.mark.parametrize("bad_items", [{"id": 1}, "not a list", None])
async def test_batch_methods_reject_non_sequences(database, bad_items):
    async with database.session() as session:
        repository = Repository(Product, session)
        with pytest.raises(ValueError):
            await repository.add_many(bad_items)
        with pytest.raises(ValueError):
            await repository.update_many(bad_items)
        with pytest.raises(ValueError, match="by must"):
            await repository.update_many([], by="typo")
        assert not session.in_transaction()
