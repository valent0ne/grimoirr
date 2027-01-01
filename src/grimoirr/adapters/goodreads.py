"""Goodreads RSS library reader and deduped to-read CSV builder."""

import csv
import io
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx
from pydantic import BaseModel

from grimoirr.models import SeriesResponse

GOODREADS_RSS_BASE_URL = "https://www.goodreads.com/review/list_rss"
GOODREADS_IMPORT_URL = "https://www.goodreads.com/review/import"
GOODREADS_TBR_SHELF = "to-read"
GOODREADS_ALL_SHELVES = "#ALL#"
GOODREADS_RSS_PER_PAGE = 100
GOODREADS_MAX_RSS_BYTES = 5_000_000
GOODREADS_MAX_CSV_ROWS = 50_000
GOODREADS_DEFAULT_SHELF = "shelved"
GOODREADS_USER_ID_RE = re.compile(r"^\d{1,20}(?:-[A-Za-z0-9_-]{1,60})?$")
_UNSAFE_XML_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
GOODREADS_CSV_COLUMNS: tuple[str, ...] = (
    "Title",
    "Author",
    "ISBN",
    "ISBN13",
    "My Rating",
    "Average Rating",
    "Publisher",
    "Binding",
    "Year Published",
    "Original Publication Year",
    "Date Read",
    "Date Added",
    "Bookshelves",
    "Exclusive Shelf",
    "My Review",
)


class GoodreadsBook(BaseModel):
    """Minimal Goodreads book entry parsed from RSS or export CSV."""

    book_id: str | None = None
    title: str
    author: str | None = None
    shelf: str = GOODREADS_DEFAULT_SHELF
    isbn: str | None = None


def validate_goodreads_user_id(raw: str) -> str:
    """Validate and return a safe Goodreads user ID (numeric or numeric-slug)."""
    uid = raw.strip()
    if not GOODREADS_USER_ID_RE.fullmatch(uid):
        raise ValueError(
            "Invalid Goodreads User ID format (expected digits or digits-username)."
        )
    return uid


def _clean_isbn(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().strip("=").strip('"').strip()
    return cleaned or None


def _primary_author(authors: str | None) -> str:
    if not authors:
        return ""
    return authors.split(",", 1)[0].strip()


def _sanitize_csv_cell(value: str) -> str:
    """Neutralize spreadsheet formula injection in generated CSV cells."""
    cleaned = value.lstrip("\t\r")
    if cleaned and cleaned[0] in ("=", "@"):
        return f"'{cleaned}"
    if len(cleaned) >= 2 and cleaned[0] in ("+", "-") and not cleaned[1].isspace():
        return f"'{cleaned}"
    return cleaned


class GoodreadsClient:
    """Async Goodreads RSS reader and CSV helper (no write API exists)."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def fetch_rss_library(
        self,
        user_id: str,
        *,
        rss_key: str | None = None,
        max_pages: int = 50,
    ) -> list[GoodreadsBook]:
        """Fetch all shelves from a user's Goodreads RSS feed with pagination."""
        uid = validate_goodreads_user_id(user_id)
        url = f"{GOODREADS_RSS_BASE_URL}/{quote(uid, safe='')}"
        books: list[GoodreadsBook] = []
        seen_ids: set[str] = set()

        async def _fetch_all(client: httpx.AsyncClient) -> None:
            for page in range(1, max_pages + 1):
                params: dict[str, str | int] = {
                    "shelf": GOODREADS_ALL_SHELVES,
                    "per_page": GOODREADS_RSS_PER_PAGE,
                    "page": page,
                }
                if rss_key:
                    params["key"] = rss_key
                try:
                    resp = await client.get(url, params=params)
                    resp.raise_for_status()
                except httpx.TimeoutException:
                    raise
                except httpx.HTTPStatusError as exc:
                    raise RuntimeError(
                        f"Goodreads returned HTTP {exc.response.status_code}."
                    ) from None
                except httpx.HTTPError:
                    raise RuntimeError("Failed to reach Goodreads RSS feed.") from None

                if len(resp.content) > GOODREADS_MAX_RSS_BYTES:
                    raise ValueError("Goodreads RSS response exceeded maximum allowed size.")

                page_books = self.parse_rss_xml(resp.text)
                if not page_books:
                    break
                new_count = 0
                for book in page_books:
                    dedupe_key = book.book_id or f"{book.title.lower()}|{book.author or ''}"
                    if dedupe_key in seen_ids:
                        continue
                    seen_ids.add(dedupe_key)
                    books.append(book)
                    new_count += 1
                if new_count == 0:
                    break

        if self._client is not None:
            await _fetch_all(self._client)
        else:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
                await _fetch_all(client)
        return books

    @staticmethod
    def parse_rss_xml(xml_text: str) -> list[GoodreadsBook]:
        """Parse Goodreads review RSS XML into GoodreadsBook items."""
        if not xml_text or not xml_text.strip():
            return []
        if _UNSAFE_XML_RE.search(xml_text):
            raise ValueError("Unsafe XML declaration in Goodreads RSS response.")
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise ValueError("Invalid Goodreads RSS XML response.") from exc
        if root.tag.lower() != "rss":
            raise ValueError("Goodreads response was not a valid RSS feed.")
        books: list[GoodreadsBook] = []
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            if not title:
                continue
            book_id = (item.findtext("book_id") or "").strip() or None
            author = (item.findtext("author_name") or "").strip() or None
            isbn = _clean_isbn(item.findtext("isbn"))
            shelves = (item.findtext("user_shelves") or "").strip()
            shelf = shelves if shelves else GOODREADS_DEFAULT_SHELF
            books.append(
                GoodreadsBook(
                    book_id=book_id,
                    title=title,
                    author=author,
                    shelf=shelf,
                    isbn=isbn,
                )
            )
        return books

    @staticmethod
    def parse_export_csv(csv_text: str) -> list[GoodreadsBook]:
        """Parse a standard Goodreads library export CSV into GoodreadsBook items."""
        if not csv_text or not csv_text.strip():
            return []
        cleaned_csv = csv_text.lstrip("\ufeff")
        books: list[GoodreadsBook] = []
        try:
            reader = csv.DictReader(io.StringIO(cleaned_csv))
            for idx, row in enumerate(reader):
                if idx >= GOODREADS_MAX_CSV_ROWS:
                    break
                title = (row.get("Title") or "").strip()
                if not title:
                    continue
                book_id = (row.get("Book Id") or "").strip() or None
                author = (row.get("Author") or "").strip() or None
                isbn = _clean_isbn(row.get("ISBN13")) or _clean_isbn(row.get("ISBN"))
                exclusive = (row.get("Exclusive Shelf") or "").strip()
                shelves = (row.get("Bookshelves") or "").strip()
                shelf = exclusive or shelves or GOODREADS_DEFAULT_SHELF
                books.append(
                    GoodreadsBook(
                        book_id=book_id,
                        title=title,
                        author=author,
                        shelf=shelf,
                        isbn=isbn,
                    )
                )
        except csv.Error as exc:
            raise ValueError("Invalid Goodreads CSV format.") from exc
        return books

    @staticmethod
    def build_tbr_csv(items: list[SeriesResponse]) -> str:
        """Build a Goodreads-compatible RFC-4180 CSV placing items on the to-read shelf."""
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(GOODREADS_CSV_COLUMNS)
        for series in items:
            year = str(series.start_year) if series.start_year else ""
            writer.writerow(
                [
                    _sanitize_csv_cell(series.title),
                    _sanitize_csv_cell(_primary_author(series.authors)),
                    "",
                    "",
                    "",
                    "",
                    _sanitize_csv_cell(series.publisher or ""),
                    "",
                    year,
                    year,
                    "",
                    "",
                    GOODREADS_TBR_SHELF,
                    GOODREADS_TBR_SHELF,
                    "",
                ]
            )
        return buf.getvalue()
