# phpBB forum to static HTML

Convert dynamic phpBB forum, that is not in use, to static HTML files.  
Motivation:

- Eliminate cyber threats that are common for dynamic PHP scripts.
- Preserve/archiv forum in a more efficient, robust and low-cost way.

## Features

1. Read all pages of the given phpBB forum, or one of its sub-forums.
2. Read forum as anonymous or authenticated user.
3. Convert, normalize and save pages as static HTML files in local folder.
4. Optionally re-saving forum's static files (inner CSS and images) in local folder.
5. Continue a paused/stopped process or redo it.
6. Optionally delete working files (DB, logs and temporary files).

## Main process

1. Get to forum's main page.
2. Optional authenticate as a registered user (with given credentials).
3. Crawl forum's "pages" and for each one:
    1. Save its HTML content.
    2. Process and update HTML, normalizing it (remove unneeded tags, update links, etc.)
    3. Output an HTML file to destination folder.

### Crawling Modes

- **Anonymous (default)**: Crawl without logging in.
- **Authenticated**: Login as a registered user before crawling.

### Crawl Data and Progress

- Updated to local SQLite DB to continue and/or update data from previous runs.

### URL Canonicalization

- **index.php**: Main page. Canonical name: `index.html`
- **viewforum.php**: Sub-forum page. Canonical prefix: `forum`
  - Relevant parameters: `f` (forum number), `start` (pagination of topics)
- **viewtopic.php**: Topic page. Canonical prefix: `topic`
  - Relevant parameters: `t` (topic number), `start` (pagination of posts)
- **profile.php**: User's profile page. Canonical prefix: `profile`
  - Relevant parameters: `u` (user number)
- **memberlist.php**: List of user's profiles. Canonical prefix: `memberlist`
  - Relevant parameters: `start` (pagination of user's profiles)

#### Example

URL: `https://movies.israel.net/forumnew/viewtopic.php?t=1402&postdays=0&postorder=asc&start=50`

- Php file path: `viewtopic.php`
- Canonical prefix: `topic`
- Relevant parameters: `t` (topic number), `start` (pagination of posts)

Canonical name: `topic_1402_page_3.html`

## Notes

- External links shouldn't be crawled.
- Not all internal links should be crawled.
- Same canonical page shouldn't be crawled more than once.
