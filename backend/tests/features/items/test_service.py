import pytest

from src.app.features.items.repositories.items import ItemRepository
from src.app.features.items.schemas.items import ItemCreate
from src.app.features.items.services.items import ItemService


@pytest.mark.unit
async def test_list_items_returns_requested_page() -> None:
    service = ItemService(ItemRepository())
    first = await service.create(ItemCreate(name="Pen"))
    second = await service.create(ItemCreate(name="Book"))

    page = await service.list_items(limit=1, offset=1)

    assert page.items == [second]
    assert page.total == 2
    assert first not in page.items


@pytest.mark.unit
async def test_list_items_offset_past_total_returns_empty() -> None:
    service = ItemService(ItemRepository())
    _ = await service.create(ItemCreate(name="Pen"))

    page = await service.list_items(limit=20, offset=10)

    assert page.items == []
    assert page.total == 1
