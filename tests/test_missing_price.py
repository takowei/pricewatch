"""A missing price must not look like a price drop to NT$0."""

from __future__ import annotations

from sqlmodel import Session

from app.repositories.product_repo import get_price_history, get_product_by_url
from app.scrapers.uniqlo import _parse_product
from app.services.ingest_service import ingest_products


def test_missing_price_does_not_overwrite_the_last_known_price(db: Session):
    url = "https://www.uniqlo.com/tw/zh_TW/product-detail.html?productCode=u1"
    good = {"productCode": "u1", "name": "Pants", "originPrice": 990, "minPrice": 590}
    broken = {"productCode": "u1", "name": "Pants", "originPrice": None, "minPrice": None}

    ingest_products(db, [_parse_product(good, "c", "t")])
    assert ingest_products(db, [_parse_product(broken, "c", "t")]) == 0

    product = get_product_by_url(db, url)
    assert product.current_sale_price == 590
    assert [h.sale_price for h in get_price_history(db, product.id)] == [590]
