import os
import shutil
import sqlite3
import pytest
from lxml import html
import urllib.parse

from storage import Storage
from parser import Parser

# Ensure we import crawler if needed, but since it requires active connections we can mock it
from crawler import Crawler

# Paths for test resources (copied from example/)
RESOURCES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "resources"))

@pytest.fixture
def clean_db():
    db_path = "test_forum.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    storage = Storage(db_path)
    yield storage
    if os.path.exists(db_path):
        os.remove(db_path)

# --- Persistence Layer (storage.py) Tests ---

def test_database_initialization(clean_db):
    assert clean_db.db_path == "test_forum.db"
    assert not clean_db.has_any_progress()
    
    # Check if index exists and can insert
    added = clean_db.add_to_queue("index.php", "index.html")
    assert added is True
    
    # Duplicate canonical insertion should return False due to ON CONFLICT DO NOTHING
    added_dup = clean_db.add_to_queue("index.php?sid=1", "index.html")
    assert added_dup is False

def test_status_updates_and_triggers(clean_db):
    clean_db.add_to_queue("index.php", "index.html")
    
    # Check next pending
    pending = clean_db.get_next_pending()
    assert pending["canonical_name"] == "index.html"
    assert pending["status"] == "PENDING"
    
    # Update status to PROCESSING
    clean_db.update_status("index.html", "PROCESSING")
    assert clean_db.get_next_pending() is None
    
    # Update status to COMPLETED and check stats
    clean_db.update_status("index.html", "COMPLETED", http_status=200)
    stats = clean_db.get_stats()
    assert stats["COMPLETED"] == 1
    assert clean_db.is_visited("index.html") is True

    # Test trigger updating updated_at timestamp
    conn = clean_db._get_conn()
    try:
        row = conn.execute("SELECT created_at, updated_at FROM pages WHERE canonical_name = 'index.html'").fetchone()
        assert row["created_at"] is not None
        assert row["updated_at"] is not None
    finally:
        conn.close()

# --- HTML Parser & Normalization (parser.py) Tests ---

def test_encoding_detection():
    # Detect from HTML meta WINDOWS-1255 tag
    raw_1255 = b'<html><head><meta http-equiv="Content-Type" content="text/html; charset=WINDOWS-1255"></head></html>'
    enc = Parser.detect_encoding(raw_1255)
    assert enc.lower() == "windows-1255"
    
    # Detect from meta charset
    raw_utf8 = b'<html><head><meta charset="utf-8"></head></html>'
    enc_utf = Parser.detect_encoding(raw_utf8)
    assert enc_utf.lower() == "utf-8"
    
    # Fallback to UTF-8
    raw_none = b'<html><head></head></html>'
    assert Parser.detect_encoding(raw_none).lower() == "utf-8"

def test_canonicalize_url():
    parser = Parser("https://movies.israel.net/forumnew/")
    
    # 1. Main Page
    canonical, page_type = parser.canonicalize_url("index.php?sid=abc")
    assert canonical == "index.html"
    assert page_type == "index"
    
    # 2. Sub-forum
    canonical, page_type = parser.canonicalize_url("viewforum.php?f=7&sid=abc")
    assert canonical == "forum_7_start_0.html"
    assert page_type == "forum"
    
    # 3. Topic
    canonical, page_type = parser.canonicalize_url("viewtopic.php?t=1402&start=25&postorder=asc")
    assert canonical == "topic_1402_start_25.html"
    assert page_type == "topic"
    
    # 4. Profile
    canonical, page_type = parser.canonicalize_url("profile.php?mode=viewprofile&u=67")
    assert canonical == "profile_67.html"
    assert page_type == "profile"

    # 5. External url
    canonical, page_type = parser.canonicalize_url("https://google.com")
    assert canonical is None
    assert page_type is None

    # 6. Search Author Page
    canonical, page_type = parser.canonicalize_url("search.php?search_author=Oren&start=25")
    assert canonical == "search_author_Oren_start_25.html"
    assert page_type == "search_author"
    
    # 7. Unsupported search query (should return None, None)
    canonical, page_type = parser.canonicalize_url("search.php?search_id=unanswered")
    assert canonical is None
    assert page_type is None

def test_relative_site_path():
    parser = Parser("https://movies.israel.net/forumnew/")
    
    # Main site page relative path
    rel = parser.get_relative_site_path("https://movies.israel.net/main.html")
    assert rel == "../main.html"
    
    # nested site page
    rel_nested = parser.get_relative_site_path("https://movies.israel.net/site/images/logo.png")
    assert rel_nested == "../site/images/logo.png"

def test_html_normalization_removals():
    parser = Parser("https://movies.israel.net/forumnew/")
    
    # Let's read our resource file for viewtopic_as_anonymous.htm if it exists
    anonymous_htm_path = os.path.join(RESOURCES_DIR, "viewtopic_as_anonymous.htm")
    if os.path.exists(anonymous_htm_path):
        with open(anonymous_htm_path, "r", encoding="windows-1255", errors="replace") as f:
            raw_html = f.read()
            
        normalized = parser.normalize_html(raw_html)
        doc = html.fromstring(normalized)
        
        # Verify Main menu spans are completely gone
        assert len(doc.xpath('//span[@class="mainmenu"]')) == 0
        
        # Verify posting.php and privmsg.php links are completely gone from tree
        assert len(doc.xpath('//a[contains(@href, "posting.php")]')) == 0
        assert len(doc.xpath('//a[contains(@href, "privmsg.php")]')) == 0
        
        # Verify copyright span is completely removed
        assert len(doc.xpath('//span[@class="copyright"]')) == 0
        
        # Verify meta tag is changed to utf-8
        meta_charset = doc.xpath('//meta[@charset="utf-8"]')
        assert len(meta_charset) > 0
        
        # Verify that internal forum links in href are rewritten
        for a in doc.xpath('//a'):
            href = a.attrib.get('href')
            if href:
                # Should not contain any dynamic viewtopic.php links
                assert "viewtopic.php" not in href

# --- Site Links Relativization Test ---

def test_site_link_normalization():
    parser = Parser("https://movies.israel.net/forumnew/")
    
    dummy_html = """
    <html>
    <body>
        <a href="https://movies.israel.net/main.html">Main Site</a>
        <a href="https://movies.israel.net/forumnew/viewtopic.php?t=1402">Thread</a>
        <a href="https://externaldomain.com/page.html">External</a>
    </body>
    </html>
    """
    
    normalized = parser.normalize_html(dummy_html)
    doc = html.fromstring(normalized)
    
    # Check site link converted to relative
    site_a = doc.xpath('//a[text()="Main Site"]')[0]
    assert site_a.attrib['href'] == '../main.html'
    assert 'target' not in site_a.attrib
    
    # Check forum link canonicalized
    forum_a = doc.xpath('//a[text()="Thread"]')[0]
    assert forum_a.attrib['href'] == 'topic_1402_start_0.html'
    
    # Check external link gets target blank and nofollow
    external_a = doc.xpath('//a[text()="External"]')[0]
    assert external_a.attrib['href'] == 'https://externaldomain.com/page.html'
    assert external_a.attrib['target'] == '_blank'
    assert external_a.attrib['rel'] == 'nofollow'

# --- Async HTTP Mock Integration Tests ---

import threading
from http.server import SimpleHTTPRequestHandler, HTTPServer

class MockForumHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # suppress logging in stderr during test run

    def do_GET(self):
        # Serve dummy pages based on path
        if self.path.endswith("/index.php") or "index.php?" in self.path:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=windows-1255")
            self.end_headers()
            # Dynamic login form
            self.wfile.write(
                b"<html><head><meta http-equiv='Content-Type' content='text/html; charset=WINDOWS-1255'></head>"
                b"<body>Mock Forum Index<form method='post' action='login.php?sid=123'><input name='username'/><input name='password'/></form></body></html>"
            )
        elif "viewforum.php" in self.path:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=windows-1255")
            self.end_headers()
            self.wfile.write(b"<html><body>Mock Forum View<a href='viewtopic.php?t=1402'>Topic Link</a></body></html>")
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        # Read the POST body to avoid httpx.ReadError due to unread sockets
        content_length = int(self.headers.get('Content-Length', 0))
        self.rfile.read(content_length)
        
        if "login.php" in self.path:
            self.send_response(200)
            # Set cookie like standard phpBB session
            self.send_header("Set-Cookie", "phpbb2db_sid=mocksession12345")
            self.end_headers()
            self.wfile.write(b"<html><body>Welcome admin (logout)</body></html>")
        else:
            self.send_response(404)
            self.end_headers()

@pytest.fixture(scope="module")
def mock_server_url():
    server = HTTPServer(("127.0.0.1", 0), MockForumHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    thread.start()
    yield f"http://127.0.0.1:{port}/forumnew/"
    server.shutdown()
    thread.join()

@pytest.mark.asyncio
async def test_async_crawler_login_and_fetch(mock_server_url):
    import traceback
    crawler = Crawler(base_url=mock_server_url, concurrency=2)
    try:
        # Test login mechanism
        success = await crawler.login("admin", "pass")
        assert success is True
    except Exception as e:
        traceback.print_exc()
        raise e
    finally:
        await crawler.close()

