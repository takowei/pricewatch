"""Regression tests for the 2026-11 security/bug review fixes."""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session

from alembic import command
from app.core import config as config_module
from app.core.config import DEFAULT_JWT_SECRET, Settings
from app.core.security import create_token
from app.models.alert import Alert
from app.repositories.product_repo import list_products
from app.scrapers import net_scraper, uniqlo
from app.services.alert_service import _prev_price
from tests.factories import make_price_history, make_product, make_user, make_watchlist


def _auth(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_token(str(user_id), 'access')}"}


# ── JWT secret guard ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "secret", [DEFAULT_JWT_SECRET, "replace-with-a-random-hex-string", "short"]
)
def test_production_rejects_weak_jwt_secret(secret):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", jwt_secret=secret)


def test_production_accepts_strong_jwt_secret():
    assert Settings(_env_file=None, app_env="production", jwt_secret="a" * 64)


def test_development_allows_default_jwt_secret():
    assert Settings(_env_file=None, app_env="development", jwt_secret=DEFAULT_JWT_SECRET)


# ── /admin/scrape gating ──────────────────────────────────────────────────────


def test_admin_scrape_disabled_without_key(client: TestClient, db):
    user = make_user(db)
    with patch("app.routers.admin.get_settings") as cfg:
        cfg.return_value.admin_api_key = ""
        resp = client.post("/admin/scrape", headers=_auth(user.id))
    assert resp.status_code == 404


def test_admin_scrape_rejects_wrong_key_even_for_valid_user(client: TestClient, db):
    user = make_user(db)
    with patch("app.routers.admin.get_settings") as cfg:
        cfg.return_value.admin_api_key = "s3cret"
        resp = client.post("/admin/scrape", headers={**_auth(user.id), "X-Admin-Key": "nope"})
    assert resp.status_code == 403


def test_admin_scrape_runs_with_key_and_blocks_concurrent_run(client: TestClient):
    from app.routers import admin

    with (
        patch("app.routers.admin.get_settings") as cfg,
        patch.object(admin.UniqloScraper, "run", return_value=[]),
        patch.object(admin.NetScraper, "run", return_value=[]),
    ):
        cfg.return_value.admin_api_key = "s3cret"
        ok = client.post("/admin/scrape", headers={"X-Admin-Key": "s3cret"})
        assert ok.status_code == 200
        assert ok.json() == {"ingested": 0}

        assert admin._scrape_lock.acquire(blocking=False)
        try:
            busy = client.post("/admin/scrape", headers={"X-Admin-Key": "s3cret"})
        finally:
            admin._scrape_lock.release()
        assert busy.status_code == 409


# ── auth: refresh checks the user, register limits ───────────────────────────


def test_refresh_rejects_deactivated_user(client: TestClient, db):
    user = make_user(db)
    refresh = create_token(str(user.id), "refresh")
    assert client.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 200
    user.is_active = False
    db.add(user)
    db.commit()
    assert client.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 401


def test_refresh_rejects_deleted_user_and_non_numeric_sub(client: TestClient):
    for sub in ("9999", "not-a-number"):
        resp = client.post("/auth/refresh", json={"refresh_token": create_token(sub, "refresh")})
        assert resp.status_code == 401


def test_register_rejects_overlong_password(client: TestClient):
    resp = client.post("/auth/register", json={"email": "long@b.com", "password": "x" * 129})
    assert resp.status_code == 422


def test_register_is_rate_limited(client: TestClient):
    codes = [
        client.post(
            "/auth/register", json={"email": f"r{i}@b.com", "password": "password123"}
        ).status_code
        for i in range(22)
    ]
    assert codes[0] == 201
    assert codes[-1] == 429


# ── PATCH semantics ───────────────────────────────────────────────────────────


def test_patch_users_me_can_unbind_telegram(client: TestClient, db):
    user = make_user(db)
    h = _auth(user.id)
    assert client.patch("/users/me", json={"telegram_chat_id": "123"}, headers=h).status_code == 200
    resp = client.patch("/users/me", json={"telegram_chat_id": None}, headers=h)
    assert resp.json()["telegram_chat_id"] is None
    # an omitted field leaves the value alone
    client.patch("/users/me", json={"telegram_chat_id": "123"}, headers=h)
    assert client.patch("/users/me", json={}, headers=h).json()["telegram_chat_id"] == "123"


def test_patch_users_me_rejects_overlong_chat_id(client: TestClient, db):
    user = make_user(db)
    resp = client.patch("/users/me", json={"telegram_chat_id": "9" * 65}, headers=_auth(user.id))
    assert resp.status_code == 422


def test_patch_watchlist_can_clear_max_price_but_not_null_keyword(client: TestClient, db):
    user = make_user(db)
    wl = make_watchlist(db, user_id=user.id, keyword="pants", max_price=500)
    h = _auth(user.id)
    resp = client.patch(f"/watchlist/{wl.id}", json={"max_price": None}, headers=h)
    assert resp.status_code == 200
    assert resp.json()["max_price"] is None
    resp = client.patch(f"/watchlist/{wl.id}", json={"keyword": None, "is_active": None}, headers=h)
    assert resp.status_code == 200
    assert resp.json()["keyword"] == "pants"
    assert resp.json()["is_active"] is True


def test_list_watchlist_includes_inactive_items(client: TestClient, db):
    user = make_user(db)
    wl = make_watchlist(db, user_id=user.id, keyword="shirt")
    h = _auth(user.id)
    client.patch(f"/watchlist/{wl.id}", json={"is_active": False}, headers=h)
    items = client.get("/watchlist", headers=h).json()
    assert [i["id"] for i in items] == [wl.id]
    assert items[0]["is_active"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"keyword": ""},
        {"keyword": "   "},
        {"keyword": "x" * 129},
        {"keyword": "ok", "max_price": -1},
        {"keyword": "ok", "max_price": 2_147_483_648},
    ],
)
def test_create_watchlist_rejects_invalid_input(client: TestClient, db, body):
    user = make_user(db)
    assert client.post("/watchlist", json=body, headers=_auth(user.id)).status_code == 422


def test_create_watchlist_strips_keyword(client: TestClient, db):
    user = make_user(db)
    resp = client.post("/watchlist", json={"keyword": "  coat "}, headers=_auth(user.id))
    assert resp.status_code == 201
    assert resp.json()["keyword"] == "coat"


# ── alerts FK: deleting a watchlist item keeps the alert history ─────────────


def test_delete_watchlist_with_alerts_keeps_alert(client: TestClient, db):
    user = make_user(db)
    wl = make_watchlist(db, user_id=user.id, keyword="pants")
    product = make_product(db)
    db.add(
        Alert(
            user_id=user.id,
            watchlist_id=wl.id,
            product_id=product.id,
            triggered_price=490,
            reason="price_drop",
        )
    )
    db.commit()

    resp = client.delete(f"/watchlist/{wl.id}", headers=_auth(user.id))
    assert resp.status_code == 204

    alerts = client.get("/alerts", headers=_auth(user.id)).json()
    assert len(alerts) == 1
    assert alerts[0]["watchlist_id"] is None


# ── migrations run on SQLite and are reversible ──────────────────────────────


def test_migrations_upgrade_and_downgrade_on_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(config_module, "_settings", Settings(_env_file=None, database_url=url))
    cfg = Config()
    cfg.set_main_option("script_location", "alembic")

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    alerts_cols = {c["name"]: c for c in inspect(engine).get_columns("alerts")}
    assert alerts_cols["watchlist_id"]["nullable"] is True
    fk = inspect(engine).get_foreign_keys("alerts")
    assert any(f["options"].get("ondelete") == "SET NULL" for f in fk)

    command.downgrade(cfg, "0001")
    alerts_cols = {c["name"]: c for c in inspect(engine).get_columns("alerts")}
    assert alerts_cols["watchlist_id"]["nullable"] is False
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from alerts")).scalar() == 0


# ── scheduler honours its env settings ───────────────────────────────────────


def test_scheduler_disabled_by_setting():
    from app.jobs import scheduler

    with patch.object(scheduler, "get_settings") as cfg:
        cfg.return_value.scheduler_enabled = False
        scheduler.stop_scheduler()
        scheduler.start_scheduler()
        assert scheduler._scheduler is None


def test_scheduler_uses_configured_hour():
    from app.jobs import scheduler

    with patch.object(scheduler, "get_settings") as cfg:
        cfg.return_value.scheduler_enabled = True
        cfg.return_value.scheduler_cron_hour = 10
        scheduler.stop_scheduler()
        scheduler.start_scheduler()
        try:
            trigger = scheduler._scheduler.get_job("scrape_all").trigger
            hour_field = next(f for f in trigger.fields if f.name == "hour")
            assert str(hour_field) == "10"
        finally:
            scheduler.stop_scheduler()


# ── pagination ordering, UTC "today" ─────────────────────────────────────────


def test_list_products_pages_are_stable_and_disjoint(db: Session):
    for i in range(5):
        make_product(db, product_url=f"https://example.com/p/{i}", name=f"p{i}")
    first = list_products(db, offset=0, limit=3)
    second = list_products(db, offset=3, limit=3)
    ids = [p.id for p in first + second]
    assert ids == sorted(ids)
    assert len(set(ids)) == 5


def test_prev_price_ignores_today_but_uses_older_records(db: Session):
    p = make_product(db)
    yesterday = make_price_history(db, p.id, 590, date(2026, 6, 1))
    today_rec = make_price_history(db, p.id, 490, date(2026, 6, 2))
    assert _prev_price([yesterday, today_rec], date(2026, 6, 2)) == 590
    # a record dated *after* "today" (UTC ahead of local) must not count as previous
    assert _prev_price([yesterday, today_rec], date(2026, 6, 1)) is None


# ── scrapers ──────────────────────────────────────────────────────────────────


def test_uniqlo_parse_survives_null_fields():
    raw = {
        "productCode": "u1",
        "name": None,
        "originPrice": 990,
        "minPrice": None,
        "mainPic": None,
        "size": None,
        "styleText": None,
    }
    p = uniqlo._parse_product(raw, "cat", "2026-11-28T00:00:00Z")
    assert p.sale_price == 990
    assert p.image_url == ""
    assert p.sizes == []


def test_uniqlo_run_skips_malformed_item_not_whole_category():
    good = {"productCode": "ok", "name": "n", "originPrice": 100, "minPrice": 80}
    bad = {"productCode": "bad", "originPrice": "not-a-number"}
    with (
        patch.object(uniqlo, "_fetch_page", return_value=([bad, good], 2)),
        patch.object(uniqlo.time, "sleep"),
    ):
        results = uniqlo.UniqloScraper().run()
    assert [r.product_url.rsplit("=", 1)[1] for r in results] == ["ok"]


def _net_raw(pid: int, **over) -> dict:
    return {
        "parent_id": pid,
        "name": f"n{pid}",
        "fake_price": 1000,
        "promotion_price": 800,
        "sizes": [{"size": "M", "color": "01Black"}],
        "image400": {"file_name": "x.jpg"},
        **over,
    }


def test_net_products_on_same_promo_page_get_distinct_urls():
    raws = [_net_raw(1), _net_raw(2), _net_raw(3)]
    with (
        patch.object(net_scraper, "_get_soup", return_value=object()),
        patch.object(net_scraper, "_extract_promotion_name", return_value="cat"),
        patch.object(net_scraper, "_extract_products", return_value=raws),
    ):
        results = net_scraper._scrape_promotion(7, "2026-11-28T00:00:00Z")
    urls = [r.product_url for r in results]
    assert len(set(urls)) == 3
    assert all(u.startswith("https://www.net-fashion.net/promotion/7") for u in urls)


def test_net_parse_survives_null_fields():
    raw = _net_raw(1, image400=None, sizes=None, name=None)
    p = net_scraper._parse_product(raw, "cat", "t", "https://x/promotion/1", "1")
    assert p.image_url == ""
    assert p.sizes == []
    assert p.name == ""
