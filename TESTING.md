# Testing Guide: phpbb2html CLI Tool

This document describes the testing architecture and explains how to run automated unit and integration tests for the `phpbb2html` archiver.

## 1. Test Architecture

Automated tests are implemented using `pytest` and target three core modules:

- **`storage.py`**: Validates SQLite initialization, uniqueness constraints on URL canonicalization, PENDING/PROCESSING queue status flows, statistics logging, and triggers automatically updating `updated_at`.
- **`parser.py`**:
  - Validates meta-tag encoding detection for Hebrew `WINDOWS-1255` and fallback encodings.
  - Validates regex/XPath canonical link remapping for forum indexes, sub-forums, post topics, and profiles.
  - Validates dynamic action links (replying, quoting, PMs, administrative moderator pages) removal.
  - Validates site links relativization (e.g. `../main.html`) and external link properties (`target="_blank"`, `rel="nofollow"`).
- **Offline HTML Normalization**: Tests structural cleanups against offline samples copied into the `tests/resources/` directory.

---

## 2. Prerequisites

Make sure the Python virtual environment (`venv`) has been created and all dependencies are installed:

```powershell
# Create venv if not present
python -m venv venv

# Install dependencies
venv\Scripts\pip install -r requirements.txt
```

---

## 3. Running the Test Suite

Run the full automated test suite using `pytest` via the virtual environment's python runner (which automatically handles path resolution of the root modules):

```powershell
venv\Scripts\python -m pytest
```

### Options & Filtering

- **Run in Verbose Mode**:

  ```powershell
  venv\Scripts\python -m pytest -v
  ```

- **Run Specific Tests**:

  ```powershell
  venv\Scripts\python -m pytest tests/test_phpbb2html.py::test_encoding_detection
  ```

- **Show stdout Print statements during execution**:

  ```powershell
  venv\Scripts\python -m pytest -s
  ```
