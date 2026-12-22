"""A product that this run did not see must not raise alerts from its old price."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlmodel import Session

from app.jobs import tasks
from app.repositories.alert_repo import list_alerts
from app.repositories.product_repo import get_product_by_url
from tests.factories import make_product, make_user, make_watchlist
from tests.test_integration_pipeline import _scraped


def test_product_not_seen_in_this_run_raises_no_alert(db: Session, engine):
    user = make_user(db)
    make_watchlist(db, user_id=user.id, keyword="Pants", max_price=800)
    gone = make_product(db, name="Old Pants", product_url="https://example.com/gone")
    gone.last_scraped_at = datetime.now(tz=timezone.utc) - timedelta(days=30)
    db.add(gone)
    db.commit()

    fresh = [_scraped(name="New Pants", url="https://example.com/new")]
    with (
        patch.object(tasks, "get_engine", return_value=engine),
        patch.object(tasks.UniqloScraper, "run", return_value=fresh),
        patch.object(tasks.NetScraper, "run", return_value=[]),
    ):
        tasks.scrape_all()

    seen = get_product_by_url(db, "https://example.com/new")
    assert [a.product_id for a in list_alerts(db, user.id)] == [seen.id]
