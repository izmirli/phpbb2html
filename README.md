# phpbb2html - Convert phpBB forum to static HTML files

[![CI Tests](https://github.com/izmirli/phpbb2html/actions/workflows/tests.yml/badge.svg)](https://github.com/izmirli/phpbb2html/actions)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](https://www.python.org/)

`phpbb2html` is a command-line utility designed to convert your old dynamic **phpBB 2.x** forums (that use DB and PHP scripts) into fully static, efficient, secure, economical, and portable HTML archives.

---

## Motivation & Benefits

Leaving legacy dynamic web software (such as old PHP forum boards) running on public servers exposes you to substantial security risks and unnecessary maintenance overhead. Archiving your forum as static HTML files delivers a range of benefits:

* **Zero Cyber Security Risk**: Legacy PHP scripts and database queries are prime targets for SQL injection, remote code execution (RCE), dynamic spamming, and cross-site scripting (XSS). Converting the board to flat HTML files completely eliminates the database and the PHP runtime engine from the front-end, making the archived site **immune to server-side exploits**.
* **Ultra-Low Hosting & Maintenance Cost**: A static site requires no database server (MySQL/MariaDB) or dynamic runtime (PHP). It can be hosted for free or for pennies on modern global CDNs and static hosts like GitHub Pages, Cloudflare Pages, Netlify, Vercel, or raw Amazon S3 / Google Cloud Storage buckets.
* **Infinite Preservation & Future-Proofing**: Standard web servers and PHP major versions deprecate old code syntax over time, eventually breaking legacy boards. Standardized HTML5 files require zero server updates or package management—they are guaranteed to render correctly in web browsers forever.
* **Universal Future-Proof Encoding (No Mojibake)**: Legacy forums from the early 2000s were built using historical, regional 8-bit encodings (like `WINDOWS-1255` for Hebrew or `WINDOWS-1256` for Arabic). Modern web browsers, CDNs, and search engines often struggle with these, resulting in garbled text (mojibake). Converting everything to standard UTF-8 Unicode ensures your archive remains readable and indexable on any modern device or platform forever.
* **Full Portability & Offline Navigation**: All internal links are beautifully rewritten as relative paths to local files. You can load and navigate the entire forum directly from a local hard drive, a USB flash drive, or any offline storage media.
* **SEO & Bookmark Continuity (No Broken Links)**: The tool automatically generates (unless you choose not to) dynamic PHP routing scripts (`viewtopic.php`, `viewforum.php`, etc.) that perform SEO-friendly `302 Found` redirects. If you host the static files on a server that supports basic PHP, old forum search engine indexes, deep bookmarks, and incoming backlinks will continue to work seamlessly.

---

## Compatibility

This tool is designed specifically for **phpBB 2.x** forums.

### Supported Versions

* **phpBB 2.0.x** (e.g., 2.0.0 through 2.0.23): **Fully Supported**.
  * **Template/Theme Dependency**: This tool relies on the use of the default **subSilver** template/theme layout, or a template derived of it (e.g. **subBlack**). The parser contains specialized rules to target and clean up subSilver-specific elements (such as `mainmenu`, `catHead`, `catBottom`, and footer copyright tables).  
  It should still will work on other templates, but might miss some clean ups.
  * The URL patterns, login behavior, and template class structure remained highly consistent throughout the entire phpBB 2.x lifecycle.

### Unsupported Versions

* **phpBB 1.x**: **Not Supported**. A uses oother query parameters and template formats incompatible with phpBB 2.x patterns.
* **phpBB 3.x** (e.g., 3.0, 3.1, 3.2, 3.3+): **Not Supported**.
  * **Login & Security Incompatibility**: phpBB 3.x utilizes CSRF protection tokens and advanced session verification on forms, which are incompatible with this tool's simple authentication sequence.
  * **URL Parameter Divergence**: The URL parameters, query patterns, and routing mechanisms differ substantially.
  * **Theme Incompatibility**: phpBB 3.x introduced the modern **proSilver** theme (fully CSS/div-based), which completely replaces the table-based **subSilver** layout. The cleanup XPaths in this tool will not target or match the HTML structure of phpBB 3.x.

---

## Key Features

1. **Intelligent URL Canonicalization**: Translates complex, dynamic URL patterns into clean static filenames:
   * Main page (`index.php`) &rarr; `index.html`
   * Forum categories (`viewforum.php?f=3&start=50`) &rarr; `forum_3_start_50.html`
   * Forum topics (`viewtopic.php?t=101&start=20`) &rarr; `topic_101_start_20.html`
   * User profiles (`profile.php?mode=viewprofile&u=15`) &rarr; `profile_15.html`
   * Member directory (`memberlist.php?start=50`) &rarr; `memberlist_start_50.html`
   * Author search pagination (`search.php?search_author=Oren&start=25`) &rarr; `search_author_Oren_start_25.html` *(Optional)*
2. **Interactive Elements Removal & Sanitization**: To ensure your archive is completely static and secure, the tool automatically strips dynamic actions and forms, including:
   * New thread creation, posting replies, and editing posts.
   * Private messages (PMs), profile configuration, registrations, and login forms.
   * Obsolete markup, such as custom style sheets meta elements, or third-party web analytics tags (e.g., Google Analytics).
   * Bulky top main navigation headers and bottom administrative/moderator actions to give a clean, distraction-free reading experience.
3. **HTML5 Modernization & Unicode Standardization**: 
   * Coerces all output pages to the clean, modern `<!DOCTYPE html>` standard and strips obsolete XML/transitional headers.
   * **Intelligent Encoding Detection & Normalization**: Automatically sniffs and decodes legacy, language-specific 8-bit character sets—including Hebrew (`WINDOWS-1255`, `ISO-8859-8`), Arabic (`WINDOWS-1256`, `ISO-8859-6`), Cyrillic, Western/Central European, and East Asian encodings—from HTTP headers and `<meta>` tags. 
   * It transparently maps standard regional ISO charsets to their superior, modern-compatible Windows codepage equivalents (ensuring proper layout rendering) and outputs all static files in standard, clean **UTF-8 Unicode**.
4. **Local Asset Portability**: Downloads all embedded forum images and stylesheets, organizing them into their original directory paths and rewriting their sources locally. This is an optional feature, not active by default.
5. **Robust Progress & Pause/Resume**: Crawl progress is stored in a lightweight local database in the output folder. If a crawl is interrupted, you can run the exact same command to resume right where you left off.
6. **Automatic PHP Redirection Routing**: Generates standard PHP redirection files in the output directory so that legacy inbound links redirect transparently to the corresponding new static page.
7. **Polite & Safe Crawling (Server Safety)**: Archiving is performed gently using a configurable asynchronous rate limiter (defaulting to 5 concurrent connections) to avoid putting load on legacy database hosts or triggering shared hosting provider rate-limit/DDoS defenses.

---

## Installation & Setup

It is highly recommended to run this utility inside a Python virtual environment (`venv`) to keep dependencies isolated and avoid cluttering your system's global Python installation.

### 1. Prerequisites

Ensure you have **Python 3.10** or newer installed.

### 2. Create and Activate a Virtual Environment

Open your terminal or command line and run:

**On Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**On Linux / macOS / Git Bash:**
```bash
python -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies

Once your virtual environment is active, install the required packages:

```bash
pip install -r requirements.txt
```

---

## Operation & How to Use

### 1. Basic Anonymous Crawling

To archive a publicly accessible phpBB 2.x forum without saving local images or stylesheets (external assets remain linked to the live forum):

```bash
python phpbb2html.py https://forum.example.com/
```

### 2. High-Fidelity Archive (Recommended)

To download all assets (images, icons, and CSS files) to have a 100% self-contained local folder that looks identical to the original forum:

```bash
python phpbb2html.py https://forum.example.com/ --imgs
```

### 3. Authenticated Crawling (For Private Forums)

If some sub-forums are restricted to logged-in users, activate authenticated mode:

```bash
python phpbb2html.py https://forum.example.com/ --authenticate --imgs
```

* **Note**: The tool will ask for your forum username and password interactively on your first run, and safely cache them in a `.env` file in your workspace so you don't have to retype them in the future.

### 4. Narrowing Crawl Scope

To only back up a specific sub-forum (e.g., only sub-forum `ID 7` and all its topics):

```bash
python phpbb2html.py https://forum.example.com/ --forum-id 7 --imgs
```

---

## Polite Crawling & Server Safety

Legacy boards are often hosted on resource-constrained web servers or shared hosting plans that can become slow or crash under heavy scraping traffic. `phpbb2html` is engineered to be **extremely gentle and respectful** of your server's health:

* **Concurrency Throttling**: Limits asynchronous requests to a maximum of 5 concurrent connections by default (easily customized via the `-c` or `--concurrency` flag).
* **Search Cache Preservation**: The unique **Three-Tier Priority Queue** prioritizes search result pagination pages first. This preserves the single logged-in session cache on the server, preventing excessive heavy query regenerations and unnecessary database load.
* **Resume Capability**: State is tracked in a local SQLite database, allowing you to pause, adjust pacing, and resume the archiving process at any time without hitting the server twice for the same pages.

---

## Command Line Arguments Reference

| Argument | Shortcut | Default | Description |
| :--- | :--- | :--- | :--- |
| `url` | *None* | *Required* | The absolute base URL of your phpBB forum (must end with `/` or point to directory). |
| `--output` | `-o` | `./html-forum` | The target local directory to save HTML archives, stylesheets, and assets. |
| `--authenticate` | `-a` | *Disabled* | Activates user session login to crawl restricted or private parts of the forum. |
| `--forum-id` | `-f` | `None` | Restricts crawling exclusively to a single sub-forum ID. |
| `--imgs` | `-i` | *Disabled* | Downloads stylesheets, avatars, and layout images locally, rewriting paths. |
| `--no-php-redirection-files` | *None* | *Disabled* | Skips the creation of legacy PHP redirection files (`viewtopic.php`, `viewforum.php`, etc.) in the output directory. |
| `--crawl-author-search` | *None* | *Disabled* | Scrapes and archives historical search result lists per author (can be resource-heavy). |
| `--concurrency` | `-c` | `5` | Maximum number of simultaneous network requests. |
| `--redo` | *None* | *Disabled* | Ignores previous database state, resets progress, and starts crawl from scratch. |
| `--max-pages` | `-m` | `None` | Limits the crawl to a maximum number of pages (ideal for testing). |
| `--console-log-level` | *None* | `WARNING` | Console output detail level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `NONE`). |
| `--file-log-level` | *None* | `INFO` | Local log file detail level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `NONE`). |

---

## Production Deployment & PHP Redirection

Once the crawl completes, copy the contents of your output directory (e.g. `./html-forum`) to your web server.

### Maintaining Dynamic URLs

If your host supports PHP, the generated files `viewforum.php`, `viewtopic.php`, `profile.php`, and `memberlist.php` will automatically capture dynamic query strings and route users:

* E.g., navigating to `http://yourdomain.com/forum/viewtopic.php?t=702&start=25` will trigger a light HTTP `302` redirect sending the browser directly to `http://yourdomain.com/forum/topic_702_start_25.html`.
* If a requested topic or page was not crawled, it redirects gracefully to the archive's `index.html`.

---

## License

This project is licensed under the **GNU General Public License v3 (GPLv3)** - see the [LICENSE](LICENSE) file for details.
