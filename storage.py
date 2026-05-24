import sqlite3
import os
from typing import Optional, List, Dict, Any

class Storage:
    def __init__(self, db_path: str = "phpbb2html.db"):
        self.db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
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
                    conn.execute("ALTER TABLE pages ADD COLUMN priority INTEGER DEFAULT 2")
                except sqlite3.OperationalError:
                    pass  # Column already exists
                try:
                    conn.execute(trigger)
                except sqlite3.OperationalError:
                    pass  # Trigger might already exist
        finally:
            conn.close()

    def add_to_queue(self, original_url: str, canonical_name: str, parent_sub_forum_id: Optional[int] = None, priority: int = 2) -> bool:
        """Adds a URL to the crawl queue if the canonical name does not exist yet."""
        query = """
        INSERT INTO pages (original_url, canonical_name, status, parent_sub_forum_id, priority)
        VALUES (?, ?, 'PENDING', ?, ?)
        ON CONFLICT(canonical_name) DO NOTHING
        """
        conn = self._get_conn()
        try:
            with conn:
                cursor = conn.execute(query, (original_url, canonical_name, parent_sub_forum_id, priority))
                return cursor.rowcount > 0
        finally:
            conn.close()

    def get_next_pending(self) -> Optional[Dict[str, Any]]:
        """Gets the next PENDING page from the queue."""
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

    def update_status(self, canonical_name: str, status: str, http_status: Optional[int] = None, error_msg: Optional[str] = None):
        """Updates the status and metadata of a page."""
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
        """Checks if a page has been crawled (completed or failed)."""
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
        """Checks if a canonical name is already in the database (any status)."""
        query = """
        SELECT 1 FROM pages WHERE canonical_name = ?
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(query, (canonical_name,))
            return cursor.fetchone() is not None
        finally:
            conn.close()

    def get_stats(self) -> Dict[str, int]:
        """Returns crawl progress statistics."""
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
        """Checks if there are any completed or processing pages in the DB."""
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
        """Resets the crawl database completely."""
        conn = self._get_conn()
        try:
            with conn:
                conn.execute("DROP TABLE IF EXISTS pages")
        finally:
            conn.close()
        self._init_db()

    def reset_processing_to_pending(self):
        """Resets stuck 'PROCESSING' pages back to 'PENDING' on restart."""
        query = "UPDATE pages SET status = 'PENDING' WHERE status = 'PROCESSING'"
        conn = self._get_conn()
        try:
            with conn:
                conn.execute(query)
        finally:
            conn.close()
