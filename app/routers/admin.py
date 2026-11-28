"""Admin router: manual scrape trigger, gated by a static admin key."""

from __future__ import annotations

import hmac
import logging
import threading

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlmodel import Session

from app.core.config import get_settings
from app.core.deps import get_db
from app.scrapers.net_scraper import NetScraper
from app.scrapers.uniqlo import UniqloScraper
from app.services.ingest_service import ingest_products

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])

# One manual scrape at a time: scraping is slow and hits external sites.
_scrape_lock = threading.Lock()


def require_admin_key(x_admin_key: str | None = Header(default=None)) -> None:
    """Reject unless ADMIN_API_KEY is configured and the header matches it."""
    expected = get_settings().admin_api_key
    if not expected:
        # Disabled: do not reveal the route exists.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if x_admin_key is None or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.post("/scrape", dependencies=[Depends(require_admin_key)])
def trigger_scrape(db: Session = Depends(get_db)) -> dict:
    """Manually trigger scrape + ingest (requires ADMIN_API_KEY)."""
    if not _scrape_lock.acquire(blocking=False):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Scrape already running")
    try:
        total = 0
        for scraper in (UniqloScraper(), NetScraper()):
            try:
                products = scraper.run()
                total += ingest_products(db, products)
            except Exception as exc:  # noqa: BLE001
                logger.error("Scrape error %s: %s", type(scraper).__name__, exc)
        return {"ingested": total}
    finally:
        _scrape_lock.release()
