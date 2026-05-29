"""
Parser Module for phpbb2html.

This module handles parsing, clean-up, link rewriting, and modern HTML5
normalization of dynamic phpBB 2.x HTML documents.
"""

import re
import urllib.parse
from lxml import html
import logging
import os

logger = logging.getLogger("phpbb2html")


class Parser:
    """Parser to canonicalize URLs, resolve internal paths, and clean/sanitize phpBB HTML structures."""

    def __init__(
        self,
        base_url: str,
        save_assets: bool = False,
        crawl_author_search: bool = False,
    ):
        """
        Initialize the Parser instance.

        :param base_url: The absolute base URL of the phpBB forum.
        :param save_assets: True to rewrite assets (CSS/images) to point to local paths.
        :param crawl_author_search: True to keep and crawl search author pagination links.
        """
        self.base_url = base_url if base_url.endswith("/") else base_url + "/"
        self.parsed_base = urllib.parse.urlparse(self.base_url)
        self.save_assets = save_assets
        self.crawl_author_search = crawl_author_search
        self.current_encoding = "utf-8"
        self.current_canonical_name = None

        # Keep track of assets to download: tuples of (absolute_url, local_relative_path)
        self.assets_to_download: set[tuple[str, str]] = set()

        # Keep track of internal links found during parsing: tuples of (absolute_url, canonical_name, page_type)
        self.discovered_links: set[tuple[str, str, str]] = set()

    def resolve_internal_url(self, url: str) -> str:
        """
        Resolve a relative URL to an absolute URL, forcing standard base schema matching.

        :param url: The relative or absolute URL to resolve.
        :return: The absolute URL resolved against base_url.
        """
        abs_url = urllib.parse.urljoin(self.base_url, url)
        parsed = urllib.parse.urlparse(abs_url)
        if parsed.netloc.lower() == self.parsed_base.netloc.lower():
            if parsed.scheme != self.parsed_base.scheme:
                parsed = parsed._replace(scheme=self.parsed_base.scheme)
                abs_url = urllib.parse.urlunparse(parsed)
        return abs_url

    @staticmethod
    def detect_encoding(raw_bytes: bytes, headers: dict | None = None) -> str:
        """
        Detect character encoding of HTML raw bytes from HTTP headers and meta elements.

        :param raw_bytes: The raw HTML response content bytes.
        :param headers: Optional dictionary of HTTP response headers.
        :return: Encodings name (e.g. 'utf-8', 'windows-1255').
        """
        detected = None

        # 1. Check HTTP headers
        if headers:
            content_type = headers.get("content-type", "")
            match = re.search(r"charset=([a-zA-Z0-9_-]+)", content_type, re.IGNORECASE)
            if match:
                detected = match.group(1).strip()

        # 2. Check meta tags in raw bytes (within first 4096 bytes)
        prefix = raw_bytes[:4096]
        if not detected:
            # Look for <meta charset="xxx"> or charset=xxx
            match = re.search(b"charset=[\"']?([a-zA-Z0-9_-]+)", prefix, re.IGNORECASE)
            if match:
                try:
                    detected = match.group(1).decode("ascii").strip()
                except Exception:
                    pass

        # 3. Fallback check for popular phpBB 2.x era local 8-bit encodings in the raw bytes prefix
        if not detected:
            prefix_upper = prefix.upper()
            common_encodings = (
                (b"WINDOWS-1255", "windows-1255"),
                (b"ISO-8859-8", "windows-1255"),   # Map standard Hebrew to Windows-1255 for better visual layout rendering
                (b"WINDOWS-1252", "windows-1252"),
                (b"ISO-8859-1", "windows-1252"),   # Map Western European to Windows-1252 (superset)
                (b"WINDOWS-1251", "windows-1251"),
                (b"ISO-8859-5", "windows-1251"),   # Cyrillic
                (b"WINDOWS-1250", "windows-1250"),
                (b"ISO-8859-2", "windows-1250"),   # Central/Eastern European
                (b"WINDOWS-1253", "windows-1253"),
                (b"ISO-8859-7", "windows-1253"),   # Greek
                (b"WINDOWS-1254", "windows-1254"),
                (b"ISO-8859-9", "windows-1254"),   # Turkish
                (b"WINDOWS-1256", "windows-1256"),
                (b"ISO-8859-6", "windows-1256"),   # Arabic
                (b"SHIFT_JIS", "shift_jis"),
                (b"EUC-JP", "euc-jp"),
                (b"GB2312", "gb2312"),
                (b"GBK", "gbk"),
                (b"BIG5", "big5"),
                (b"EUC-KR", "euc-kr"),
                (b"TIS-620", "tis-620"),
            )

            for signature, encoding_name in common_encodings:
                if signature in prefix_upper:
                    detected = encoding_name
                    break

        if not detected:
            detected = "utf-8"

        # Normalize detected/fallback charset to superior compatible Windows/standard codepages
        detected_lower = detected.lower()
        normalization_map = {
            "iso-8859-8": "windows-1255",
            "iso-8859-1": "windows-1252",
            "iso-8859-5": "windows-1251",
            "iso-8859-2": "windows-1250",
            "iso-8859-7": "windows-1253",
            "iso-8859-9": "windows-1254",
            "iso-8859-6": "windows-1256",
        }

        return normalization_map.get(detected_lower, detected_lower)

    def canonicalize_url(self, url: str) -> tuple[str | None, str | None]:
        """
        Canonicalize a raw internal phpBB dynamic URL to a clean static filename.

        Maps pages like viewtopic.php, viewforum.php, etc. to standard filenames.

        :param url: The dynamic internal link to canonicalize.
        :return: A tuple of (canonical_filename, page_type). Both elements are None if the URL is external.
        """
        # Resolve to absolute first
        abs_url = self.resolve_internal_url(url)
        parsed_url = urllib.parse.urlparse(abs_url)

        # Check if it belongs to the same domain and forum directory path
        if parsed_url.netloc.lower() != self.parsed_base.netloc.lower():
            return None, None

        if not parsed_url.path.startswith(self.parsed_base.path):
            return None, None

        # Extract file basename (e.g., viewtopic.php)
        basename = os.path.basename(parsed_url.path)
        if not basename:
            basename = "index.php"

        enc = getattr(self, "current_encoding", "utf-8")
        params = urllib.parse.parse_qs(parsed_url.query, encoding=enc)

        # 1. index.php
        if basename == "index.php":
            return "index.html", "index"

        # 2. viewforum.php
        elif basename == "viewforum.php":
            f_val = params.get("f")
            if f_val:
                forum_id = f_val[0]
                start_val = params.get("start")
                start = start_val[0] if start_val else "0"
                return f"forum_{forum_id}_start_{start}.html", "forum"

        # 3. viewtopic.php
        elif basename == "viewtopic.php":
            # Handle direct post link (p=xxxx) -> check if it has anchor
            p_val = params.get("p")
            t_val = params.get("t")
            anchor = f"#{parsed_url.fragment}" if parsed_url.fragment else ""

            if t_val:
                topic_id = t_val[0]
                start_val = params.get("start")
                start = start_val[0] if start_val else "0"
                return f"topic_{topic_id}_start_{start}.html{anchor}", "topic"
            elif p_val:
                # If it's a post ID only, we don't know the topic or page unless we query the DB or server.
                # In phpBB, a link viewtopic.php?p=8044#8044 is a jump-to-post.
                # We return it as an anchor-only canonical representation if t is missing.
                post_id = p_val[0]
                return f"#{post_id}", "post_anchor"

        # 4. profile.php
        elif basename == "profile.php":
            mode_val = params.get("mode")
            # Only support viewprofile
            if mode_val and mode_val[0] == "viewprofile":
                u_val = params.get("u")
                if u_val:
                    return f"profile_{u_val[0]}.html", "profile"
            return None, None

        # 5. memberlist.php
        elif basename == "memberlist.php":
            start_val = params.get("start")
            start = start_val[0] if start_val else "0"
            return f"memberlist_start_{start}.html", "memberlist"

        # 6. search.php (Only allow search_author)
        elif basename == "search.php":
            author_val = params.get("search_author")
            if author_val:
                # Make safe for file names (unquote and strip characters)
                author = urllib.parse.unquote(author_val[0]).strip()
                # Clean filename characters (keep alphanumeric, Hebrew, spaces, underscores, dashes)
                safe_author = re.sub(r"[^\w\s\u0590-\u05FF-]", "_", author)
                start_val = params.get("start")
                start = start_val[0] if start_val else "0"
                return (
                    f"search_author_{safe_author}_start_{start}.html",
                    "search_author",
                )

            # If it's a search_id link on a search_author page, map it to search_author
            search_id_val = params.get("search_id")
            current_canonical = getattr(self, "current_canonical_name", None)
            if search_id_val and current_canonical:
                match = re.match(
                    r"search_author_(.*)_start_\d+\.html", current_canonical
                )
                if match:
                    safe_author = match.group(1)
                    start_val = params.get("start")
                    start = start_val[0] if start_val else "0"
                    return (
                        f"search_author_{safe_author}_start_{start}.html",
                        "search_author",
                    )

        return None, None

    def get_relative_site_path(self, url: str) -> str:
        """
        Calculate relative path for same-site non-forum links to keep them working offline.

        :param url: The absolute same-site URL to rewrite.
        :return: The relative path (e.g. '../main.html').
        """
        abs_url = self.resolve_internal_url(url)
        parsed_url = urllib.parse.urlparse(abs_url)

        # Check if same site
        if parsed_url.netloc.lower() != self.parsed_base.netloc.lower():
            return url

        # Calculate relative path from the forum base directory
        # Let's count directories in base_url path
        forum_path = self.parsed_base.path
        if not forum_path.endswith("/"):
            forum_path = os.path.dirname(forum_path) + "/"

        target_path = parsed_url.path

        # Calculate how many levels up to go to reach the common site root or directory
        # Since we save all output HTML directly in output/ folder, the relative structure to the actual web server remains identical.
        forum_dir = forum_path
        if forum_dir.startswith("/"):
            forum_dir = forum_dir[1:]
        target_file = target_path
        if target_file.startswith("/"):
            target_file = target_file[1:]

        # Count slashes in forum_dir
        levels_up = forum_dir.count("/")
        prefix = "../" * levels_up if levels_up > 0 else ""

        # Construct the target path relative to the root
        rel_path = prefix + target_file

        # Append query/fragment if exists
        query_str = f"?{parsed_url.query}" if parsed_url.query else ""
        fragment_str = f"#{parsed_url.fragment}" if parsed_url.fragment else ""

        return rel_path + query_str + fragment_str

    def _should_remove_link(self, href: str) -> bool:
        """
        Check if a dynamic link (e.g. posting, PMs, administrative) should be stripped.

        :param href: The URL to inspect.
        :return: True if the link must be stripped, False otherwise.
        """
        parsed = urllib.parse.urlparse(self.resolve_internal_url(href))
        basename = os.path.basename(parsed.path)

        if basename in ["posting.php", "privmsg.php", "modcp.php", "login.php"]:
            return True

        # Remove general search.php links, EXCEPT search_author
        if basename == "search.php":
            enc = getattr(self, "current_encoding", "utf-8")
            params = urllib.parse.parse_qs(parsed.query, encoding=enc)
            if "search_author" in params:
                return not self.crawl_author_search

            # Keep search_id links if we are currently on a search_author page (for pagination)
            if "search_id" in params:
                if not self.crawl_author_search:
                    return True
                current_canonical = getattr(self, "current_canonical_name", None)
                if current_canonical and re.match(
                    r"search_author_(.*)_start_\d+\.html", current_canonical
                ):
                    return False
            return True

        # Also remove profile.php links that are editprofile or register
        if basename == "profile.php":
            enc = getattr(self, "current_encoding", "utf-8")
            params = urllib.parse.parse_qs(parsed.query, encoding=enc)
            mode = params.get("mode", [""])[0]
            if mode in ["register", "editprofile", "sendpassword"]:
                return True

        return False

    def normalize_html(
        self,
        html_unicode: str,
        encoding: str = "utf-8",
        canonical_name: str | None = None,
    ) -> str:
        """
        Clean, sanitize, and modernize the parsed HTML document using XPath and relative rewriting.

        Enforces HTML5 standards, strips obsolete tags, clears Google Analytics scripts,
        removes interactive action nodes, and standardizes charset to UTF-8.

        :param html_unicode: The raw decoded HTML page content as a unicode string.
        :param encoding: Encodings to use when parsing query string parameters.
        :param canonical_name: Optional current page canonical name to handle search author mapping.
        :return: Modernized, sanitized, and normalized HTML5 string.
        """
        self.current_encoding = encoding
        self.current_canonical_name = canonical_name

        # Strip any leading <?xml ...?> XML declarations to avoid lxml Unicode string parsing errors
        html_unicode = re.sub(
            r"^\s*<\?xml[^>]*\?>\s*", "", html_unicode, flags=re.IGNORECASE
        )

        try:
            doc = html.fromstring(html_unicode)
        except Exception as e:
            logger.error(f"Failed to parse HTML with lxml: {e}")
            return html_unicode

        # --- XPath removals as per requirements ---

        # 0. head-link elements of forum navigation: //head/link[not(@rel="stylesheet")]
        for link in doc.xpath(
            '//head/link[not(translate(@rel, "STYLESHEET", "stylesheet")="stylesheet")]'
        ):
            link.getparent().remove(link)

        # 1. top forum main menu: //span[@class="mainmenu"]/ancestor::table[1]
        for tbl in doc.xpath('//span[@class="mainmenu"]/ancestor::table[1]'):
            if tbl.getparent() is not None:
                tbl.getparent().remove(tbl)

        # 2. catHead table row: //td[@class="catHead"]/ancestor::tr[1]
        for tr in doc.xpath('//td[@class="catHead"]/ancestor::tr[1]'):
            if tr.getparent() is not None:
                tr.getparent().remove(tr)

        # 3. catBottom table row: //td[@class="catBottom"]/ancestor::tr[1]
        for tr in doc.xpath('//td[@class="catBottom"]/ancestor::tr[1]'):
            if tr.getparent() is not None:
                tr.getparent().remove(tr)

        # 4. footer actions table: //form[@name="jumpbox"]/ancestor::table[1] or contains login
        # Also remove any forms that action login.php
        for tbl in doc.xpath('//form[@name="jumpbox"]/ancestor::table[1]'):
            if tbl.getparent() is not None:
                tbl.getparent().remove(tbl)

        # Completely remove any forms targeting login.php (including their input fields and tables)
        for form in doc.xpath('//form[contains(@action, "login.php")]'):
            if form.getparent() is not None:
                form.getparent().remove(form)

        # For search.php forms, if they wrap tables (e.g., search results), unwrap them; otherwise remove them
        for form in doc.xpath('//form[contains(@action, "search.php")]'):
            if len(form.xpath(".//table")) > 0:
                form.drop_tag()
            else:
                if form.getparent() is not None:
                    form.getparent().remove(form)

        # 4b. Remove groupcp.php links along with their ancestor span[@class="gensmall"]
        for span in doc.xpath(
            '//a[contains(@href, "groupcp.php")]/ancestor::span[@class="gensmall"]'
        ):
            if span.getparent() is not None:
                span.getparent().remove(span)

        # 4c. Remove search_author links from profiles when crawl_author_search is disabled
        if not self.crawl_author_search:
            for a in doc.xpath(
                '//a[contains(@href, "search.php?search_author=") and @class="genmed"]'
            ):
                if a.getparent() is not None:
                    a.getparent().remove(a)

        # 5. forum cr span: //span[@class="copyright"]
        # Remove copyright spans entirely
        for span in doc.xpath('//span[@class="copyright"]'):
            # Also look for parent td or cells to clean up
            parent = span.getparent()
            if parent is not None:
                parent.remove(span)

        # 6. Google analytics scripts/comments
        # We find comments containing "Google analytics" and scripts
        comments = doc.xpath('//comment()[contains(., "Google analytics")]')
        for comment in comments:
            # Remove following sibling scripts if they look like GA
            curr = comment.getnext()
            for _ in range(3):
                if curr is not None and curr.tag == "script":
                    nxt = curr.getnext()
                    curr.getparent().remove(curr)
                    curr = nxt
                else:
                    break
            comment.getparent().remove(comment)

        # Clean any script elements with GA references
        for script in doc.xpath("//script"):
            text = script.text or ""
            if (
                "google-analytics.com" in text
                or "GoogleAnalyticsObject" in text
                or "_gat" in text
            ):
                if script.getparent() is not None:
                    script.getparent().remove(script)

        # --- Link Rewriting & Deletion ---

        # Process all anchors
        for a in doc.xpath("//a"):
            href = a.attrib.get("href")
            if not href:
                continue

            # Check if it is a dynamic action link to be completely removed
            if self._should_remove_link(href):
                parent = a.getparent()
                if parent is not None:
                    parent.remove(a)
                continue

            # Check if it's an internal forum link
            canonical, page_type = self.canonicalize_url(href)
            if canonical and page_type is not None:
                a.attrib["href"] = canonical
                abs_url = self.resolve_internal_url(href)
                self.discovered_links.add((abs_url, canonical, page_type))
            else:
                # Check if it is a site link (non-forum link)
                abs_url = self.resolve_internal_url(href)
                parsed_url = urllib.parse.urlparse(abs_url)

                if parsed_url.netloc.lower() == self.parsed_base.netloc.lower():
                    # Same site link -> convert to relative site link
                    a.attrib["href"] = self.get_relative_site_path(href)
                else:
                    # External link -> add blank/nofollow
                    a.attrib["target"] = "_blank"
                    a.attrib["rel"] = "nofollow"

        # --- Asset Processing (CSS and Images) ---

        if self.save_assets:
            # Process Stylesheets
            for link in doc.xpath(
                '//link[translate(@rel, "STYLESHEET", "stylesheet")="stylesheet"]'
            ):
                href = link.attrib.get("href")
                if href:
                    abs_asset = self.resolve_internal_url(href)
                    parsed_asset = urllib.parse.urlparse(abs_asset)
                    if parsed_asset.netloc.lower() == self.parsed_base.netloc.lower():
                        if parsed_asset.path.startswith(self.parsed_base.path):
                            local_path = parsed_asset.path.lstrip("/")
                            base_path_stripped = self.parsed_base.path.lstrip("/")
                            if local_path.startswith(base_path_stripped):
                                local_path = local_path[len(base_path_stripped) :]
                            self.assets_to_download.add((abs_asset, local_path))
                            link.attrib["href"] = local_path
                        else:
                            link.attrib["href"] = self.get_relative_site_path(href)

            # Process Images
            for img in doc.xpath("//img"):
                src = img.attrib.get("src")
                if src:
                    abs_asset = self.resolve_internal_url(src)
                    parsed_asset = urllib.parse.urlparse(abs_asset)
                    if parsed_asset.netloc.lower() == self.parsed_base.netloc.lower():
                        if parsed_asset.path.startswith(self.parsed_base.path):
                            local_path = parsed_asset.path.lstrip("/")
                            base_path_stripped = self.parsed_base.path.lstrip("/")
                            if local_path.startswith(base_path_stripped):
                                local_path = local_path[len(base_path_stripped) :]
                            self.assets_to_download.add((abs_asset, local_path))
                            img.attrib["src"] = local_path
                        else:
                            img.attrib["src"] = self.get_relative_site_path(src)

            # Process Input Images
            for inp in doc.xpath('//input[@type="image"]'):
                src = inp.attrib.get("src")
                if src:
                    abs_asset = self.resolve_internal_url(src)
                    parsed_asset = urllib.parse.urlparse(abs_asset)
                    if parsed_asset.netloc.lower() == self.parsed_base.netloc.lower():
                        if parsed_asset.path.startswith(self.parsed_base.path):
                            local_path = parsed_asset.path.lstrip("/")
                            base_path_stripped = self.parsed_base.path.lstrip("/")
                            if local_path.startswith(base_path_stripped):
                                local_path = local_path[len(base_path_stripped) :]
                            self.assets_to_download.add((abs_asset, local_path))
                            inp.attrib["src"] = local_path
                        else:
                            inp.attrib["src"] = self.get_relative_site_path(src)

        # --- Ensure UTF-8 Meta Tag is present and correct ---

        # Remove any old Content-Type meta tags
        for meta in doc.xpath(
            '//meta[translate(@http-equiv, "CONTENT-TYPE", "content-type")="content-type"]'
        ):
            meta.getparent().remove(meta)
        for meta in doc.xpath(
            '//meta[translate(@http-equiv, "CONTENT-STYLE-TYPE", "content-style-type")="content-style-type"]'
        ):
            meta.getparent().remove(meta)
        for meta in doc.xpath("//meta[@charset]"):
            meta.getparent().remove(meta)

        # Create new <meta charset="utf-8">
        head_tags = doc.xpath("//head")
        if head_tags:
            meta_utf8 = html.Element("meta", charset="utf-8")
            head_tags[0].insert(0, meta_utf8)

        # Return clean HTML string with modern DOCTYPE
        html_str = html.tostring(doc, encoding="unicode", method="html")
        # Standardize HTML doctype to modern HTML5 standard
        html_str = re.sub(
            r"^\s*(<!DOCTYPE[^>]*>|<\?xml[^>]*>)?\s*",
            "<!DOCTYPE html>\n",
            html_str,
            flags=re.IGNORECASE,
        )
        return html_str
