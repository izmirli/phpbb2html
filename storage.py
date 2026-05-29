"""
Storage Module for phpbb2html.

This module provides persistent SQLite storage for tracking the crawling progress,
crawled pages, priority-based queuing, and crawl statistics.
"""

import sqlite3
from typing import Any


class Storage:
    """SQLite-backed storage manager to track crawling queue, progress, and page metadata."""

    def __init__(self, db_path: str = "phpbb2html.db"):
        """
        Initialize the Storage instance and establish/migrate the database.

        :param db_path: Path to the SQLite database file.
        """
        self.db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """
        Create and return a new SQLite database connection with row factory set.

        :return: SQLite connection object.
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        """Initialize the database schema, indexes, trigger, and perform schema migrations."""
        schema = """
        CREATE TABLE IF NOT EXISTS pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_url TEXT NOT NULL,
            canonical_name TEXT UNIQUE NOT NULL,
            status TEXT DEFAULT 'PENDING',
            parent_sub_forum_id INTEGER,
            priority INTEGER DEFAULT 2,
            http_status INTEGER,
            error_msg TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_pages_status ON pages(status);
        CREATE INDEX IF NOT EXISTS idx_pages_canonical ON pages(canonical_name);
        CREATE INDEX IF NOT EXISTS idx_pages_priority_id ON pages(priority, id);
        """

        trigger = """
        CREATE TRIGGER IF NOT EXISTS trg_pages_updated_at
        AFTER UPDATE ON pages
        BEGIN
            UPDATE pages SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
        END;
        """

        conn = self._get_conn()
        try:
            with conn:
                conn.executescript(schema)
                # Try to add priority column if it does not exist (for backwards compatibility migration)
                try:
                    conn.execute(
                        "ALTER TABLE pages ADD COLUMN priority INTEGER DEFAULT 2"
                    )
                except sqlite3.OperationalError:
                    pass  # Column already exists
                try:
                    conn.execute(trigger)
                except sqlite3.OperationalError:
                    pass  # Trigger might already exist
        finally:
            conn.close()

    def add_to_queue(
        self,
        original_url: str,
        canonical_name: str,
        parent_sub_forum_id: int | None = None,
        priority: int = 2,
    ) -> bool:
        """
        Add a dynamic URL and its canonical name to the crawl queue if not already queued.

        :param original_url: The original dynamic dynamic phpBB URL.
        :param canonical_name: The target clean static filename.
        :param parent_sub_forum_id: The ID of the parent sub-forum, if restricted/nested.
        :param priority: Crawl priority (0=high-priority pagination, 1=new search, 2=default).
        :return: True if the page was successfully added, False if it was already queued.
        """
        query = """
        INSERT INTO pages (original_url, canonical_name, status, parent_sub_forum_id, priority)
        VALUES (?, ?, 'PENDING', ?, ?)
        ON CONFLICT(canonical_name) DO NOTHING
        """
        conn = self._get_conn()
        try:
            with conn:
                cursor = conn.execute(
                    query, (original_url, canonical_name, parent_sub_forum_id, priority)
                )
                return cursor.rowcount > 0
        finally:
            conn.close()

    def get_next_pending(self) -> dict[str, Any] | None:
        """
        Retrieve the next pending page from the queue ordered by priority and ID.

        :return: A dictionary containing 'id', 'original_url', 'canonical_name', and 'parent_sub_forum_id', or None if the queue is empty.
        """
        query = """
        SELECT id, original_url, canonical_name, status, parent_sub_forum_id
        FROM pages
        WHERE status = 'PENDING'
        ORDER BY priority ASC, id ASC
        LIMIT 1
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(query)
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
        finally:
            conn.close()

    def update_status(
        self,
        canonical_name: str,
        status: str,
        http_status: int | None = None,
        error_msg: str | None = None,
    ):
        """
        Update the crawling status and response metadata for a canonical page.

        :param canonical_name: The clean static filename representing the page.
        :param status: The new crawling status (e.g., 'PROCESSING', 'COMPLETED', 'FAILED').
        :param http_status: The HTTP response status code, if available.
        :param error_msg: The error message details if the fetch failed.
        """
        query = """
        UPDATE pages
        SET status = ?, http_status = ?, error_msg = ?
        WHERE canonical_name = ?
        """
        conn = self._get_conn()
        try:
            with conn:
                conn.execute(query, (status, http_status, error_msg, canonical_name))
        finally:
            conn.close()

    def is_visited(self, canonical_name: str) -> bool:
        """
        Check if a page has already been crawled (either successfully completed or failed).

        :param canonical_name: The clean static filename to check.
        :return: True if the page has been visited, False otherwise.
        """
        query = """
        SELECT 1 FROM pages
        WHERE canonical_name = ? AND status IN ('COMPLETED', 'FAILED')
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(query, (canonical_name,))
            return cursor.fetchone() is not None
        finally:
            conn.close()

    def exists_in_db(self, canonical_name: str) -> bool:
        """
        Check if a canonical page exists in the database under any crawling status.

        :param canonical_name: The clean static filename to check.
        :return: True if the page exists in the database, False otherwise.
        """
        query = """
        SELECT 1 FROM pages WHERE canonical_name = ?
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(query, (canonical_name,))
            return cursor.fetchone() is not None
        finally:
            conn.close()

    def get_all_canonical_names(self) -> set[str]:
        """
        Retrieve all canonical names present in the database to initialize the in-memory cache.

        :return: A set of all canonical filenames currently in the database.
        """
        query = "SELECT canonical_name FROM pages"
        conn = self._get_conn()
        try:
            cursor = conn.execute(query)
            return {row["canonical_name"] for row in cursor.fetchall()}
        finally:
            conn.close()

    def get_stats(self) -> dict[str, int]:
        """
        Retrieve current statistics of the crawl session by status counts.

        :return: A dictionary mapping status strings to their respective page counts.
        """
        query = """
        SELECT status, COUNT(*) as cnt
        FROM pages
        GROUP BY status
        """
        stats = {"PENDING": 0, "PROCESSING": 0, "COMPLETED": 0, "FAILED": 0}
        conn = self._get_conn()
        try:
            cursor = conn.execute(query)
            for row in cursor.fetchall():
                stats[row["status"]] = row["cnt"]
        finally:
            conn.close()
        return stats

    def has_any_progress(self) -> bool:
        """
        Check if there are any pages with COMPLETED, PROCESSING, or FAILED status in the database.

        :return: True if the crawl session has any existing progress, False if it is completely fresh.
        """
        query = """
        SELECT 1 FROM pages WHERE status IN ('COMPLETED', 'PROCESSING', 'FAILED') LIMIT 1
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(query)
            return cursor.fetchone() is not None
        finally:
            conn.close()

    def reset_db(self):
        """Drop the existing pages table and recreate a clean database schema from scratch."""
        conn = self._get_conn()
        try:
            with conn:
                conn.execute("DROP TABLE IF EXISTS pages")
        finally:
            conn.close()
        self._init_db()

    def reset_processing_to_pending(self):
        """
        Reset any pages marked as 'PROCESSING' back to 'PENDING'.

        This cleans up stuck statuses from previous aborted runs when resuming a crawl session.
        """
        query = "UPDATE pages SET status = 'PENDING' WHERE status = 'PROCESSING'"
        conn = self._get_conn()
        try:
            with conn:
                conn.execute(query)
        finally:
            conn.close()
