import asyncio
import httpx
import logging
from lxml import html
import urllib.parse
from typing import Optional, Dict, Any, Tuple
from parser import Parser

logger = logging.getLogger("phpbb2html")

class Crawler:
    def __init__(self, base_url: str, concurrency: int = 5, timeout_secs: int = 10):
        self.base_url = base_url if base_url.endswith('/') else base_url + '/'
        self.semaphore = asyncio.Semaphore(concurrency)
        self.timeout = httpx.Timeout(timeout_secs, connect=5.0)
        self.last_encoding = "utf-8"
        
        # httpx client with redirected following enabled and cookie jar persistence
        self.client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=self.timeout,
            headers={"User-Agent": "phpbb2html Archiver/1.0 (Static Archiving CLI)"}
        )

    async def close(self):
        """Closes the underlying HTTP client."""
        await self.client.aclose()

    async def fetch_page_raw(self, url: str) -> Tuple[bytes, dict, int]:
        """Fetches a page as raw bytes and returns (bytes, headers, status_code)."""
        abs_url = urllib.parse.urljoin(self.base_url, url)
        parsed = urllib.parse.urlparse(abs_url)
        parsed_base = urllib.parse.urlparse(self.base_url)
        if parsed.netloc.lower() == parsed_base.netloc.lower():
            if parsed.scheme != parsed_base.scheme:
                parsed = parsed._replace(scheme=parsed_base.scheme)
                abs_url = urllib.parse.urlunparse(parsed)

        async with self.semaphore:
            logger.debug(f"Fetching: {abs_url}")
            response = await self.client.get(abs_url)
            response.raise_for_status()
            # return response bytes, lowercased headers, and status code
            headers = {k.lower(): v for k, v in response.headers.items()}
            return response.content, headers, response.status_code

    async def fetch_page_decoded(self, url: str) -> Tuple[str, int]:
        """Fetches a page, dynamically detects its encoding, decodes to unicode string, and returns it."""
        try:
            content_bytes, headers, status_code = await self.fetch_page_raw(url)
            encoding = Parser.detect_encoding(content_bytes, headers)
            self.last_encoding = encoding
            logger.debug(f"Detected encoding '{encoding}' for {url}")
            
            try:
                html_str = content_bytes.decode(encoding)
            except Exception as e:
                logger.warning(f"Failed decoding '{url}' with '{encoding}', falling back to latin1: {e}")
                html_str = content_bytes.decode("latin1", errors="replace")
                
            return html_str, status_code
        except Exception as e:
            logger.error(f"Error fetching page {url}: {e}")
            raise

    async def download_asset(self, abs_url: str) -> bytes:
        """Downloads an asset (image, stylesheet, etc.) as raw bytes."""
        parsed = urllib.parse.urlparse(abs_url)
        parsed_base = urllib.parse.urlparse(self.base_url)
        if parsed.netloc.lower() == parsed_base.netloc.lower():
            if parsed.scheme != parsed_base.scheme:
                parsed = parsed._replace(scheme=parsed_base.scheme)
                abs_url = urllib.parse.urlunparse(parsed)

        async with self.semaphore:
            logger.debug(f"Downloading asset: {abs_url}")
            response = await self.client.get(abs_url)
            response.raise_for_status()
            return response.content

    async def login(self, username: str, password: str) -> bool:
        """
        Attempts to authenticate with the forum using the provided credentials.
        First requests index.php to find the login form and any hidden inputs (like sid),
        then submits the POST request to login.php.
        """
        try:
            logger.info("Initializing authentication flow...")
            
            # 1. Fetch index.php to find login form and sid
            index_html, _ = await self.fetch_page_decoded("index.php")
            doc = html.fromstring(index_html)
            
            # Find any login form (method=post, action contains login.php)
            forms = doc.xpath('//form[contains(@action, "login.php")]')
            login_url = "login.php"
            form_data = {}
            
            if forms:
                form = forms[0]
                action = form.attrib.get("action", "")
                if action:
                    login_url = action
                
                # Extract hidden input fields
                hidden_inputs = form.xpath('.//input[@type="hidden"]')
                for inp in hidden_inputs:
                    name = inp.attrib.get("name")
                    value = inp.attrib.get("value", "")
                    if name:
                        form_data[name] = value
            
            # Add standard credentials and login flag
            # Standard phpBB2 login form names: username, password, login
            form_data.update({
                "username": username,
                "password": password,
                "login": "Log in"
            })
            
            abs_login_url = urllib.parse.urljoin(self.base_url, login_url)
            logger.info(f"Submitting credentials POST to {abs_login_url}...")
            
            # 2. Submit credentials POST
            response = await self.client.post(abs_login_url, data=form_data)
            response.raise_for_status()
            
            # Check if login succeeded: the response should not prompt for login again, 
            # and should set the appropriate session cookies.
            # Usually, phpBB redirects or shows a confirmation page. Let's check for redirect or cookies.
            logger.info("Login POST submitted successfully.")
            
            # We check the cookies in our client cookie jar
            cookies = dict(self.client.cookies)
            logger.debug(f"Cookies in jar: {list(cookies.keys())}")
            
            # A valid phpBB session usually sets a _sid cookie
            has_sid = any("sid" in k for k in cookies.keys())
            if has_sid:
                logger.info("Authentication appears successful (session cookies detected).")
                return True
            else:
                logger.warning("No explicit session cookies detected in jar, checking response content...")
                # To be absolutely sure, check if the username is visible in the page text (e.g. log out)
                # Since Hebrew might be WINDOWS-1255, decode response using detected encoding
                encoding = Parser.detect_encoding(response.content, response.headers)
                resp_text = response.content.decode(encoding, errors="ignore")
                
                if username in resp_text or "logout" in resp_text.lower() or "יציאה" in resp_text:
                    logger.info("Authentication successful (username/logout keyword found in response).")
                    return True
                    
            logger.warning("Authentication might have failed (no confirmation indicators found).")
            return False
            
        except Exception as e:
            logger.exception("Error occurred during authentication")
            return False
