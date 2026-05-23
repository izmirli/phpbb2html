# Product Requirements Document: phpbb2html

## Overview

The `phpbb2html` is a tool designed to convert a given phpBB forum, 
whose pages are dynamically generated (by PHP scripts), to preserve it 
as static HTML files. 
Usually needed for avoiding cyber risks of dynamic PHP mechanism, 
and/or for archival purposes.
It reads forum pages as anonymous or authenticated user, normalize HTML 
content for static use, and outputs the results to a destination folder.  

## Goals

1. Get pages of given phpBB forum. All or just pages for one of its sub-forums. 
2. Provide option for reading forum as authenticated user (default is anonymous).
3. Normalize pages, by removing/updting HTML elements, to ensure usability as static files.
4. Ensure efficient yet harmless crawling of forum.
5. Support continuing unfinished process, or redoing it from scratch.
6. Optionally delete working files (DB, logs, and temporary files).

## Features

### Core Process

1. Add URL of the forum's main page to the crawl queue (with its canonical name).
2. Optionally, login to forum as a registered user using provided credentials.
3. Pop URL of a forum page from the crawl queue and process it by:
    - Read and save raw HTML to working folder and/or DB.
    - Normalization pass #1: Remove unnecessary tags from the HTML content.
    - Optionally save inner CSS and image files to same-name sub-folders in destination folder.
    - Extract URLs of internal forum links and:
        - Get URL's canonical name.
        - Skip if already processed.
        - Add to crawl queue.
    - Normalization pass #2: Updating inner file paths (links, images, etc.).
    - Output processed HTML to a destination folder.

### Crawling

#### Modes

- **Authentication Mode**:
  - **Anonymous**: Default mode that crawls without logging in.
  - **Authenticated**: Adds an initial login stage before continue as a registered user.
- **Scope Mode**:
  - **Full**: Default mode that crawls all available forum pages.
  - **Sub-forum**: Crawls just the given sub-forum.
- **Static Save Mode**:
  - **Off**: Default mode that saves just dynamic generated HTML (forum pages).
  - **On**: Save forum's static files as well (CSS and image files).

#### Intencity

Use asynchronous concurrency to be fast and efficient, but intencity should be limited so as not to overload or disrupt the site/server.

### Data Management

- Store crawl data and progress in a local SQLite database to allow continuation or updates from previous runs.  

### URL Canonicalization

Map phpBB URLs to canonical names for consistent processing and storage:  

- **index.php**: Main page → `index.html`
- **viewforum.php**: Sub-forum pages → `forum_<forum_number>_start_<start_number>.html`
- **viewtopic.php**: Topic pages → `topic_<topic_number>_start_<start_number>.html`
- **profile.php**: User profile pages → `profile_<user_number>.html`
- **memberlist.php**: User list pages → `memberlist_start_<start_number>.html`

The parts in the angle brackets are dynamic and will be replaced by the relevant numbers. These numbers will be extracted from the Query String part of the URL.  

- **viewforum.php**: Sub-forum page. Canonical prefix: `forum`
  - Relevant keys: `f` (forum number), `start` (pagination of topics)
- **viewtopic.php**: Topic page. Canonical prefix: `topic`
  - Relevant keys: `t` (topic number), `start` (pagination of posts)
- **profile.php**: User's profile page. Canonical prefix: `profile`
  - Relevant keys: `u` (user number)
- **memberlist.php**: List of user's profiles. Canonical prefix: `memberlist`
  - Relevant keys: `start` (pagination of user's profiles)

Other keys in the URL's Query String should be ignored (e.g. the "sid" key for sessions should be ignored).  

#### Example of URL Canonicalization

Original full URL:  
`https://movies.israel.net/forumnew/viewtopic.php?t=1402&postdays=0&postorder=asc&start=50`

- Original PHP file path: `viewtopic.php`
- Canonical prefix: `topic`
- Relevant query string keys: `t` (topic number), `start` (pagination of posts)
- Canonical name: `topic_1402_start_50`

New HTML file path (and URL): `topic_1402_start_50.html`

## Constraints

1. External links should not be crawled.
2. Not all internal links should be crawled; only relevant ones based on canonicalization rules.
3. Avoid crawling the same canonical page more than once.

## Non-Functional Requirements

1. The tool should be efficient and avoid redundant processing.
2. The SQLite database should be lightweight and optimized for quick lookups and updates.
3. The output HTML files should be clean, normalized, and ready for static hosting.

## Optional

1. Add support for additional phpBB URL patterns if needed.
2. Provide a configuration file for customizable crawling rules.
3. Implement Async crawling for improved performance.
