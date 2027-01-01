"""Goodreads library export CSV reader and deduped to-read CSV builder."""

import csv
import io

from pydantic import BaseModel

from grimoirr.models import SeriesResponse

GOODREADS_IMPORT_URL = "https://www.goodreads.com/review/import"
GOODREADS_TBR_SHELF = "to-read"
GOODREADS_MAX_CSV_ROWS = 50_000
GOODREADS_DEFAULT_SHELF = "shelved"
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
    """Minimal Goodreads book entry parsed from an export CSV."""

    book_id: str | None = None
    title: str
    author: str | None = None
    shelf: str = GOODREADS_DEFAULT_SHELF
    isbn: str | None = None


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
    """Goodreads CSV helper (Goodreads retired user RSS feeds and has no write API)."""

    @staticmethod
    def parse_export_csv(csv_text: str) -> list[GoodreadsBook]:
        """Parse a standard Goodreads library export CSV into GoodreadsBook items."""
        if not csv_text or not csv_text.strip():
            return []
        cleaned_csv = csv_text.lstrip("\ufeff")
        books: list[GoodreadsBook] = []
        try:
            reader = csv.DictReader(io.StringIO(cleaned_csv))
            if not reader.fieldnames or "Title" not in reader.fieldnames:
                raise ValueError("Invalid Goodreads CSV: missing 'Title' column.")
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
