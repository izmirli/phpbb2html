# Technical Design Document: phpbb2html

## 1. Introduction

This document outlines the technical implementation details for the `phpbb2html` tool, based on the requirements defined in the Product Requirements Document (PRD).

## 2. Technology Stack

* **Language**: Python 3.14+
* **Networking**: `httpx` (Async support for efficient crawling)
* **Parsing**: `lxml` (High-performance HTML parsing and XPath support)
* **Storage**: `sqlite3` (Standard library, lightweight local database)
* **CLI**: `argparse` (Standard library, command-line argument parsing)
* **Logging**: `logging` (Standard library, flexible event logging system)

## 3. System Architecture

The application will be designed using a modular architecture to separate concerns between crawling, parsing, and data persistence.

### 3.1 Modules

1. **`phpbb2html.py`**:
    * Entry point of the application.
    * Parses CLI arguments using `argparse`.
    * Initializes the database.
    * Orchestrates the crawling loop.

2. **`storage.py`**:
    * Manages the SQLite connection.
    * Handles CRUD operations for the crawl queue and history.

3. **`crawler.py`**:
    * Manages the `httpx.AsyncClient`.
    * Handles authentication (login flow).
    * Enforces concurrency limits (using `asyncio.Semaphore`).
    * Fetches raw HTML content.

4. **`parser.py`**:
    * Implements URL canonicalization logic.
    * Parses HTML using `lxml`.
    * Extracts links for the queue.
    * Normalizes HTML (removes unwanted tags, rewrites links).

### 3.2 Data Flow

1. **Initialization**: DB is set up; Seed URL (Main Page) is added to the queue if not present.
2. **Crawl Loop**:
    * Fetch next `PENDING` URL from DB.
    * Request URL via `crawler`.
    * Pass raw HTML to `parser`.
    * `parser` extracts new (form-internal) links -> Canonicalize -> Add to DB queue unless already there (use `crawler` for last part?).
    * `parser` cleans HTML -> Save to disk.
    * Update URL status to `COMPLETED` in DB (via `crawler`?).
3. **End Report**: End status, Statistcs, errores (if any), output location.

## 4. Data Schema (SQLite)

A single table `pages` will track the state of the crawl.

```sql
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_url TEXT NOT NULL,
    canonical_name TEXT UNIQUE NOT NULL, -- The calculated filename (e.g., topic_1402_page_3)
    status TEXT DEFAULT 'PENDING',       -- PENDING, PROCESSING, COMPLETED, FAILED
    local_path TEXT,                     -- Path to the saved HTML file (RETHINK - might be redundant)
    http_status INTEGER,                 -- HTTP return code (200, 404, etc.)
    error_msg TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

## 5. Implementation Details

### 5.1 URL Canonicalization Strategy

The `parser` module will implement a mapping function `canonicalize_url(url) -> str`.

**Logic:**

1. Parse URL query parameters.
2. Identify page type (`viewtopic`, `viewforum`, etc.) to be used as `prefix` value.
3. Extract ID numbers (`t`, `f`, `u`) and pagination number (`start` - if it doesn't exist, default is `start=0`).
4. Calculate Page Number: `page_num = (start // items_per_page) + 1`.
    * *Note*: `items_per_page` defaults to 25 (based on PRD example) but should be configurable or auto-detected.
5. Construct string: `{prefix}_{id}_page_{page_num}`.

### 5.2 Authentication

If credentials are provided:

1. `crawler` initiates a GET request to the login page to fetch any necessary hidden tokens (e.g., `sid`).
2. Sends a POST request with `username`, `password`, and `login` fields.
3. `httpx.AsyncClient` automatically persists cookies for subsequent requests.

### 5.3 HTML Normalization & Cleaning

Using `lxml` and XPath:

1. **Link Rewriting**: Iterate over all `<a>` tags. If `href` matches an internal phpBB pattern, convert it to the `canonical_name` + `.html`.
2. **Cleanup**:
    * Remove `<script>` tags.
    * Remove specific comments (e.g., `<!-- Google analytics -->`).
    * Remove elements with `class="noprint"` or similar if applicable.
3. **Structure**: Ensure `<!DOCTYPE html>` and `<meta charset="utf-8">` are present.

### 5.4 Concurrency Control

* Use `asyncio.gather` or a worker queue pattern.
* Limit concurrent HTTP requests using `asyncio.Semaphore(n)` where `n` is defined via CLI (default 5) to respect the "Intercity" (Intensity) constraint.

## 6. CLI Interface

```bash
python phpbb2html.py [URL] [OPTIONS]
```

**Arguments:**

* `url`: Base URL of the phpBB forum.
* `--output`, `-o`: Directory to save static files (default: `./html-forum`).
* `--authenticate`, `-a`: Activate authenticated user mode (uses `.env` or prompts interactively).
* `--concurrency`, `-c`: Max concurrent requests (default: 5).
* `--imgs`, `-i`: Save static assets (CSS/images) keeping directory structure.
* `--forum-id`, `-f`: Restricts crawl scope to a specific sub-forum ID.
* `--redo`: Start fresh crawl, ignoring previous progress.
* `--console-log-level`: Logging level for console output (DEBUG, INFO, WARNING, ERROR, CRITICAL, NONE) (default: WARNING).
* `--file-log-level`: Logging level for file output (DEBUG, INFO, WARNING, ERROR, CRITICAL, NONE) (default: INFO).
* `--max-pages`, `-m`: Limit the maximum number of pages to crawl (perfect for trial runs).

## 7. Error Handling

* **Network Errors**: Retry logic (exponential backoff) for 5xx errors or timeouts.
* **404 Errors**: Mark as `FAILED` in DB and log.
* **Parsing Errors**: Log error, save raw HTML for debugging, mark as `FAILED`.
* **Database Errors**: Log and gracefully exit.
