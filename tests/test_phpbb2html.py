import os
import pytest
import threading
from http.server import SimpleHTTPRequestHandler, HTTPServer
from lxml import html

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
        row = conn.execute(
            "SELECT created_at, updated_at FROM pages WHERE canonical_name = 'index.html'"
        ).fetchone()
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

    # Detect from HTML meta WINDOWS-1256 tag (Arabic)
    raw_1256 = b'<html><head><meta http-equiv="Content-Type" content="text/html; charset=WINDOWS-1256"></head></html>'
    assert Parser.detect_encoding(raw_1256).lower() == "windows-1256"

    # Detect from HTML meta ISO-8859-6 tag (Arabic, normalizes to windows-1256)
    raw_iso6 = b'<html><head><meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-6"></head></html>'
    assert Parser.detect_encoding(raw_iso6).lower() == "windows-1256"

    # Detect from meta charset
    raw_utf8 = b'<html><head><meta charset="utf-8"></head></html>'
    enc_utf = Parser.detect_encoding(raw_utf8)
    assert enc_utf.lower() == "utf-8"

    # Fallback to UTF-8
    raw_none = b"<html><head></head></html>"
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
    canonical, page_type = parser.canonicalize_url(
        "viewtopic.php?t=1402&start=25&postorder=asc"
    )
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
    canonical, page_type = parser.canonicalize_url(
        "search.php?search_author=Oren&start=25"
    )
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
    rel_nested = parser.get_relative_site_path(
        "https://movies.israel.net/site/images/logo.png"
    )
    assert rel_nested == "../site/images/logo.png"


def test_html_normalization_removals():
    parser = Parser("https://movies.israel.net/forumnew/")

    # Let's read our resource file for viewtopic_as_anonymous.htm if it exists
    anonymous_htm_path = os.path.join(RESOURCES_DIR, "viewtopic_as_anonymous.htm")
    if os.path.exists(anonymous_htm_path):
        with open(
            anonymous_htm_path, "r", encoding="windows-1255", errors="replace"
        ) as f:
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
        for a in doc.xpath("//a"):
            href = a.attrib.get("href")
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
    assert site_a.attrib["href"] == "../main.html"
    assert "target" not in site_a.attrib

    # Check forum link canonicalized
    forum_a = doc.xpath('//a[text()="Thread"]')[0]
    assert forum_a.attrib["href"] == "topic_1402_start_0.html"

    # Check external link gets target blank and nofollow
    external_a = doc.xpath('//a[text()="External"]')[0]
    assert external_a.attrib["href"] == "https://externaldomain.com/page.html"
    assert external_a.attrib["target"] == "_blank"
    assert external_a.attrib["rel"] == "nofollow"


# --- Async HTTP Mock Integration Tests ---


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
            self.wfile.write(
                b"<html><body>Mock Forum View<a href='viewtopic.php?t=1402'>Topic Link</a></body></html>"
            )
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        # Read the POST body to avoid httpx.ReadError due to unread sockets
        content_length = int(self.headers.get("Content-Length", 0))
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


# --- New Improvements Tests ---


def test_hebrew_search_author_canonicalization():
    parser = Parser("https://movies.israel.net/forumnew/")

    # 1. English search author
    canonical, page_type = parser.canonicalize_url(
        "search.php?search_author=Oren&start=25"
    )
    assert canonical == "search_author_Oren_start_25.html"
    assert page_type == "search_author"

    # 2. Hebrew search author with windows-1255 encoding
    parser.current_encoding = "windows-1255"
    canonical, page_type = parser.canonicalize_url(
        "search.php?search_author=%F7%F8%EF&start=0"
    )
    assert canonical == "search_author_קרן_start_0.html"
    assert page_type == "search_author"


def test_asset_processing_and_filtering():
    parser = Parser("https://movies.israel.net/forumnew/", save_assets=True)

    dummy_html = """
    <html>
    <head>
        <link rel="stylesheet" href="templates/subSilver/theme.css">
        <link rel="stylesheet" href="../css/site_theme.css">
        <link rel="stylesheet" href="https://external.com/style.css">
    </head>
    <body>
        <img src="images/logo.gif">
        <img src="../wall-e/in_space.jpg">
        <img src="https://external.com/image.png">

        <input type="image" src="images/submit.gif">
        <input type="image" src="../assets/action.gif">
        <input type="image" src="https://external.com/button.png">
    </body>
    </html>
    """

    normalized = parser.normalize_html(dummy_html)
    doc = html.fromstring(normalized)

    # Check Stylesheets
    stylesheets = doc.xpath('//link[@rel="stylesheet"]')
    assert stylesheets[0].attrib["href"] == "templates/subSilver/theme.css"
    assert stylesheets[1].attrib["href"] == "../css/site_theme.css"
    assert stylesheets[2].attrib["href"] == "https://external.com/style.css"

    # Check Images
    imgs = doc.xpath("//img")
    assert imgs[0].attrib["src"] == "images/logo.gif"
    assert imgs[1].attrib["src"] == "../wall-e/in_space.jpg"
    assert imgs[2].attrib["src"] == "https://external.com/image.png"

    # Check Input Images
    inps = doc.xpath('//input[@type="image"]')
    assert inps[0].attrib["src"] == "images/submit.gif"
    assert inps[1].attrib["src"] == "../assets/action.gif"
    assert inps[2].attrib["src"] == "https://external.com/button.png"

    # Verify what gets downloaded: only those inside /forumnew/ should be downloaded!
    download_urls = [url for url, path in parser.assets_to_download]
    assert (
        "https://movies.israel.net/forumnew/templates/subSilver/theme.css"
        in download_urls
    )
    assert "https://movies.israel.net/forumnew/images/logo.gif" in download_urls
    assert "https://movies.israel.net/forumnew/images/submit.gif" in download_urls

    # Verify that external site assets and external domain assets are NOT downloaded
    assert "https://movies.israel.net/css/site_theme.css" not in download_urls
    assert "https://movies.israel.net/wall-e/in_space.jpg" not in download_urls
    assert "https://movies.israel.net/assets/action.gif" not in download_urls
    assert "https://external.com/style.css" not in download_urls
    assert "https://external.com/image.png" not in download_urls
    assert "https://external.com/button.png" not in download_urls


# --- New Search Author and Form Unwrapping Tests ---


def test_safe_form_unwrapping():
    parser = Parser("https://movies.israel.net/forumnew/")

    # Form wrapping a table should be dropped (unwrapped) to preserve the table
    dummy_html_wrap = """
    <html>
    <body>
        <form method="post" action="search.php">
            <table>
                <tr>
                    <td>Results table content should stay</td>
                </tr>
            </table>
        </form>

        <form method="get" action="search.php">
            <input type="text" name="search_author">
            <input type="submit" value="Search">
        </form>
    </body>
    </html>
    """

    normalized = parser.normalize_html(dummy_html_wrap)
    doc = html.fromstring(normalized)

    # 1. The form wrapping the table should be unwrapped (tag stripped, content kept)
    assert len(doc.xpath('//form[contains(@action, "search.php")]')) == 0
    assert len(doc.xpath("//table")) == 1
    assert "Results table content should stay" in "".join(doc.itertext())

    # 2. The simple search form should be completely removed (no inputs remain)
    assert len(doc.xpath("//input")) == 0


def test_search_pagination_preservation_and_canonicalization():
    parser = Parser("https://movies.israel.net/forumnew/", crawl_author_search=True)

    # Normalize with current_canonical representing Oren's search page
    dummy_html = """
    <html>
    <body>
        <a href="search.php?search_id=1375378358&amp;start=25">2</a>
        <a href="search.php?search_id=1375378358&amp;start=50">3</a>
        <a href="search.php?search_id=1375378358&amp;start=75">4</a>
    </body>
    </html>
    """

    # If we normalize without canonical_name context, these dynamic links are treated as generic search and removed
    norm_no_context = parser.normalize_html(dummy_html, canonical_name=None)
    doc_no = html.fromstring(norm_no_context)
    assert len(doc_no.xpath("//a")) == 0

    # If we normalize with the canonical name context of a search author page:
    norm_with_context = parser.normalize_html(
        dummy_html, canonical_name="search_author_Oren the Snark_start_0.html"
    )
    doc_with = html.fromstring(norm_with_context)

    # The links should be fully preserved and canonicalized to search_author filenames!
    links = doc_with.xpath("//a")
    assert len(links) == 3
    assert links[0].attrib["href"] == "search_author_Oren%20the%20Snark_start_25.html"
    assert links[1].attrib["href"] == "search_author_Oren%20the%20Snark_start_50.html"
    assert links[2].attrib["href"] == "search_author_Oren%20the%20Snark_start_75.html"


def test_space_containing_author_canonicalization():
    parser = Parser("https://movies.israel.net/forumnew/")

    # Test that an author name with spaces (Oren the Snark) parses correctly
    canonical, page_type = parser.canonicalize_url(
        "search.php?search_author=Oren+the+Snark&start=0"
    )
    assert canonical == "search_author_Oren the Snark_start_0.html"
    assert page_type == "search_author"


def test_resolve_internal_url_scheme_normalization():
    parser = Parser("https://movies.israel.net/forumnew/")

    # 1. Same site http -> should force to https
    resolved = parser.resolve_internal_url(
        "http://movies.israel.net/forumnew/viewtopic.php?t=100"
    )
    assert resolved == "https://movies.israel.net/forumnew/viewtopic.php?t=100"

    # 2. Same site https -> stays https
    resolved_https = parser.resolve_internal_url(
        "https://movies.israel.net/forumnew/viewtopic.php?t=100"
    )
    assert resolved_https == "https://movies.israel.net/forumnew/viewtopic.php?t=100"

    # 3. External domain http -> stays http (no domain scheme coercion)
    resolved_ext = parser.resolve_internal_url("http://external.com/page.html")
    assert resolved_ext == "http://external.com/page.html"


def test_three_tier_queue_priority(clean_db):
    # Insert normal pages (Priority 2), a search initiation (Priority 1), and a search pagination (Priority 0)
    clean_db.add_to_queue("viewtopic.php?t=1", "topic_1_start_0.html", priority=2)
    clean_db.add_to_queue(
        "search.php?search_author=Oren", "search_author_Oren_start_0.html", priority=1
    )
    clean_db.add_to_queue(
        "search.php?search_id=123&start=25",
        "search_author_Oren_start_25.html",
        priority=0,
    )
    clean_db.add_to_queue("viewtopic.php?t=2", "topic_2_start_0.html", priority=2)

    # Verify the popped order matches priority ASC, id ASC
    # Pop 1 should be search pagination (Priority 0)
    p1 = clean_db.get_next_pending()
    assert p1["canonical_name"] == "search_author_Oren_start_25.html"
    clean_db.update_status(p1["canonical_name"], "COMPLETED")

    # Pop 2 should be search initiation (Priority 1)
    p2 = clean_db.get_next_pending()
    assert p2["canonical_name"] == "search_author_Oren_start_0.html"
    clean_db.update_status(p2["canonical_name"], "COMPLETED")

    # Pop 3 should be topic_1 (Priority 2, lower id than topic_2)
    p3 = clean_db.get_next_pending()
    assert p3["canonical_name"] == "topic_1_start_0.html"
    clean_db.update_status(p3["canonical_name"], "COMPLETED")

    # Pop 4 should be topic_2 (Priority 2)
    p4 = clean_db.get_next_pending()
    assert p4["canonical_name"] == "topic_2_start_0.html"
    clean_db.update_status(p4["canonical_name"], "COMPLETED")

    assert clean_db.get_next_pending() is None


def test_crawl_author_search_option():
    # 1. Disabled (Default)
    parser_disabled = Parser(
        "https://movies.israel.net/forumnew/", crawl_author_search=False
    )
    assert parser_disabled.crawl_author_search is False
    assert parser_disabled._should_remove_link("search.php?search_author=Oren") is True

    canonical, page_type = parser_disabled.canonicalize_url(
        "search.php?search_author=Oren"
    )
    assert canonical == "search_author_Oren_start_0.html"
    assert page_type == "search_author"

    profile_html = '<td><span class="genmed"><a href="search.php?search_author=Oren" class="genmed">Find all posts by Oren</a></span></td>'
    normalized_disabled = parser_disabled.normalize_html(profile_html)
    doc_disabled = html.fromstring(normalized_disabled)
    # The search_author link should be completely removed
    assert (
        len(doc_disabled.xpath('//a[contains(@href, "search.php?search_author=")]'))
        == 0
    )

    # 2. Enabled
    parser_enabled = Parser(
        "https://movies.israel.net/forumnew/", crawl_author_search=True
    )
    assert parser_enabled.crawl_author_search is True
    assert parser_enabled._should_remove_link("search.php?search_author=Oren") is False

    canonical_en, page_type_en = parser_enabled.canonicalize_url(
        "search.php?search_author=Oren"
    )
    assert canonical_en == "search_author_Oren_start_0.html"
    assert page_type_en == "search_author"

    normalized_enabled = parser_enabled.normalize_html(profile_html)
    doc_enabled = html.fromstring(normalized_enabled)
    # The search_author link should be preserved
    assert (
        len(
            doc_enabled.xpath('//a[contains(@href, "search_author_Oren_start_0.html")]')
        )
        == 1
    )


def test_modern_doctype_and_legacy_meta_removal():
    parser = Parser("https://movies.israel.net/forumnew/")

    # 1. Input HTML has XML tag, legacy XHTML transitional DOCTYPE, and Content-Style-Type tag
    legacy_html = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html>
<head>
    <meta http-equiv="Content-Style-Type" content="text/css" />
    <title>Test Page</title>
</head>
<body>
    <p>Test</p>
</body>
</html>
"""

    normalized = parser.normalize_html(legacy_html)

    # 2. Assert first line is standard <!DOCTYPE html>
    assert normalized.startswith("<!DOCTYPE html>\n")

    # 3. Assert old Content-Style-Type meta is completely removed
    doc = html.fromstring(normalized)
    assert (
        len(
            doc.xpath(
                '//meta[translate(@http-equiv, "CONTENT-STYLE-TYPE", "content-style-type")="content-style-type"]'
            )
        )
        == 0
    )
