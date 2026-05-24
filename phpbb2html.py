import asyncio
import os
import sys
import argparse
import logging
import urllib.parse
from typing import Optional
from getpass import getpass
from dotenv import load_dotenv
from storage import Storage
from crawler import Crawler
from parser import Parser

# Config logging
logger = logging.getLogger("phpbb2html")

# Globally accessible log levels dictionary mapping standard string names to their numeric values
LOG_LEVELS = {'NONE': 60} | logging.getLevelNamesMapping()

def setup_logging(console_level_name: str, file_level_name: str, output_dir: Optional[str] = None):
    console_level = LOG_LEVELS[console_level_name.upper()]
    file_level = LOG_LEVELS[file_level_name.upper()]

    # The logger itself must allow both levels
    logger.setLevel(min(console_level, file_level))

    formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Console Handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(console_level)
    logger.addHandler(console_handler)
    
    # File Handler in Output Directory
    if output_dir:
        try:
            os.makedirs(output_dir, exist_ok=True)
            log_file = os.path.join(output_dir, "phpbb2html.log")
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setFormatter(formatter)
            file_handler.setLevel(file_level)
            logger.addHandler(file_handler)
        except Exception as e:
            # Fallback if output dir is unwritable initially
            pass
    
    # Also silence third party libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)

def prompt_confirm(prompt_text: str, default: bool = True) -> bool:
    """Helper to prompt user for confirmation y/n with a default."""
    suffix = " (Y/n)" if default else " (y/N)"
    val = input(prompt_text + suffix + ": ").strip().lower()
    if not val:
        return default
    return val.startswith('y')

def handle_authentication(authenticate: bool) -> Optional[tuple[str, str]]:
    """Handles credentials loading from .env, confirmations, and interactive prompting."""
    if not authenticate:
        return None

    # Load dot env file
    load_dotenv()
    
    username = os.getenv("USERNAME")
    password = os.getenv("PASSWORD")
    
    use_env = False
    if username and password:
        print(f"\n[Auth] Found credentials in .env for user: [{username}]")
        if prompt_confirm("[Auth] Do you want to use these credentials?", default=True):
            use_env = True
            
    if not use_env:
        print("\n[Auth] Please enter your credentials:")
        username = input("  Forum username: ").strip()
        while not username:
            username = input("  Username cannot be empty. Forum username: ").strip()
            
        password = getpass("  Forum password: ").strip()
        while not password:
            password = getpass("  Password cannot be empty. Forum password: ").strip()
            
        # Save back to .env
        try:
            with open(".env", "w", encoding="utf-8") as f:
                f.write(f"USERNAME={username}\nPASSWORD={password}\n")
            print("[Auth] Credentials saved to .env for future runs.")
        except Exception as e:
            logger.warning(f"Failed to save credentials to .env: {e}")
            
    return username, password

async def crawl_forum(args):
    # 1. Setup Output Directories
    output_dir = os.path.abspath(args.output)
    os.makedirs(output_dir, exist_ok=True)
    
    logger.info(" ----- START -----")
    
    # 2. Initialize Persistence
    db_path = os.path.join(output_dir, "phpbb2html.db")
    storage = Storage(db_path)
    
    # 3. Handle Continuation / Redo
    if storage.has_any_progress() and not args.redo:
        print(f"\n[Queue] Existing crawl progress found in database ({db_path}).")
        if prompt_confirm("[Queue] Do you want to resume the previous crawl?", default=True):
            logger.info("Resuming crawl and recovering stuck tasks...")
            storage.reset_processing_to_pending()
        else:
            logger.info("Resetting crawl database and starting fresh...")
            storage.reset_db()
    elif args.redo:
        logger.info("Ignoring previous progress (--redo set). Resetting database...")
        storage.reset_db()

    # 4. Handle Sub-forum Scope Boundaries
    sub_forum_id = None
    if args.forum_id is not None:
        try:
            sub_forum_id = int(args.forum_id)
            logger.info(f"Crawl scope restricted to Sub-forum ID: {sub_forum_id}")
        except ValueError:
            logger.error("Sub-forum ID must be an integer.")
            sys.exit(1)

    # 5. Initialize Engine Components
    crawler = Crawler(base_url=args.url, concurrency=args.concurrency)
    parser = Parser(base_url=args.url, save_assets=args.imgs, crawl_author_search=args.crawl_author_search)
    
    # 6. Perform Authentication if requested
    credentials = handle_authentication(args.authenticate)
    if credentials:
        username, password = credentials
        login_success = await crawler.login(username, password)
        if not login_success:
            logger.error("Authentication failed. Aborting crawl.")
            await crawler.close()
            sys.exit(1)
            
    # 7. Add Seed URL to Database Queue
    # Prepare base Parser instance for seed url canonicalization
    if sub_forum_id is not None:
        seed_url = f"viewforum.php?f={sub_forum_id}&start=0"
    else:
        seed_url = "index.php"
        
    canonical_seed, _ = parser.canonicalize_url(seed_url)
    if not canonical_seed:
        logger.error(f"Failed to canonicalize seed URL: {seed_url}")
        await crawler.close()
        sys.exit(1)
        
    storage.add_to_queue(seed_url, canonical_seed, parent_sub_forum_id=sub_forum_id)

    # 8. Core Crawl Loop
    logger.info("Starting crawl loop...")
    downloaded_assets = set()
    pages_crawled = 0
    
    while True:
        # Get next pending page
        page = storage.get_next_pending()
        if not page:
            logger.info("No more pending pages in the queue. Crawl complete!")
            break
            
        # Check max pages constraint
        if args.max_pages is not None and pages_crawled >= args.max_pages:
            logger.info(f"\nCrawl limit of {args.max_pages} pages reached. Stopping.")
            break
            
        page_id = page["id"]
        original_url = page["original_url"]
        canonical_name = page["canonical_name"]
        page_sub_forum_id = page["parent_sub_forum_id"]
        
        logger.info(f"Processing ({page_id}): {original_url} -> {canonical_name}")
        storage.update_status(canonical_name, "PROCESSING")
        
        try:
            # Fetch content and decode dynamically
            html_content, status_code = await crawler.fetch_page_decoded(original_url)
            
            # Reset discovered lists in parser
            parser.discovered_links.clear()
            
            # Normalize and clean HTML
            normalized_html = parser.normalize_html(html_content, encoding=crawler.last_encoding, canonical_name=canonical_name)
            
            # Write static file
            out_file_path = os.path.join(output_dir, canonical_name)
            # Create subdirectories if canonical name includes them (e.g. anchor subfiles)
            os.makedirs(os.path.dirname(out_file_path), exist_ok=True)
            
            with open(out_file_path, "w", encoding="utf-8") as f:
                f.write(normalized_html)
                
            logger.debug(f"Saved normalized HTML to {out_file_path}")
            
            # Extract and filter discovered internal links
            for abs_link, link_canonical, page_type in parser.discovered_links:
                if page_type == "post_anchor" or link_canonical.startswith("#"):
                    continue
                # Resolve link params to double-check sub-forum constraints
                parsed_link = urllib.parse.urlparse(abs_link)
                link_params = urllib.parse.parse_qs(parsed_link.query)
                
                is_in_scope = False
                
                if sub_forum_id is None:
                    # Full Scope: Everything is in-scope
                    is_in_scope = True
                else:
                    # Sub-forum Scope Boundaries:
                    # 1. If it's a forum index page, only allow the target sub-forum f=7
                    if page_type == "forum":
                        f_param = link_params.get("f")
                        if f_param and int(f_param[0]) == sub_forum_id:
                            is_in_scope = True
                            
                    # 2. If it's a topic, allow it if discovered on a page belonging to sub-forum 7
                    elif page_type == "topic":
                        # If the current page belongs to sub-forum 7, this topic belongs to sub-forum 7
                        if page_sub_forum_id == sub_forum_id:
                            is_in_scope = True
                            
                    # 3. If it's a profile page, allow it if found on a topic or page belonging to sub-forum 7
                    elif page_type == "profile":
                        if page_sub_forum_id == sub_forum_id:
                            is_in_scope = True
                            
                    # 4. If index page is linked, we add it to crawl queue so index.html exists
                    elif page_type == "index":
                        is_in_scope = True

                    # 5. If it's a search_author page, allow it if found on a topic or page belonging to sub-forum 7
                    elif page_type == "search_author":
                        if page_sub_forum_id == sub_forum_id:
                            is_in_scope = True

                if is_in_scope:
                    # Strip any anchor parts from canonical name when inserting in queue
                    queue_canonical = link_canonical.split('#')[0]
                    # Also strip anchor from link when adding to queue to avoid duplicates
                    queue_url = abs_link.split('#')[0]
                    
                    if page_type == "search_author":
                        # Check if it is a pagination page (start > 0)
                        parsed_link = urllib.parse.urlparse(abs_link)
                        link_params = urllib.parse.parse_qs(parsed_link.query)
                        start_param = link_params.get("start")
                        start_val = int(start_param[0]) if start_param else 0
                        
                        if start_val > 0:
                            priority = 0  # Highest priority: active search pagination
                        else:
                            priority = 1  # Medium priority: new search initiation
                    else:
                        priority = 2  # Lowest priority: regular pages
                        
                    storage.add_to_queue(
                        original_url=queue_url,
                        canonical_name=queue_canonical,
                        parent_sub_forum_id=sub_forum_id,
                        priority=priority
                    )
            
            # Save downloaded static assets
            if args.imgs:
                for asset_url, local_path in parser.assets_to_download:
                    if local_path not in downloaded_assets:
                        try:
                            asset_bytes = await crawler.download_asset(asset_url)
                            full_asset_path = os.path.join(output_dir, local_path)
                            os.makedirs(os.path.dirname(full_asset_path), exist_ok=True)
                            
                            with open(full_asset_path, "wb") as f:
                                f.write(asset_bytes)
                                
                            downloaded_assets.add(local_path)
                            logger.debug(f"Downloaded asset {asset_url} to {full_asset_path}")
                        except Exception as ae:
                            logger.warning(f"Failed to download asset {asset_url}: {ae}")
            
            # Successfully completed page
            storage.update_status(canonical_name, "COMPLETED", status_code)
            
        except Exception as e:
            logger.error(f"Failed to process page {original_url}: {e}")
            storage.update_status(canonical_name, "FAILED", error_msg=str(e))
            
        pages_crawled += 1
            
        # Display Progress Stats
        stats = storage.get_stats()
        print(f"Crawl Progress: Completed: {stats['COMPLETED']} | Pending: {stats['PENDING']} | Failed: {stats['FAILED']} | Processing: {stats['PROCESSING']}", end="\r")

    # 9. Clean up and report
    await crawler.close()
    
    stats = storage.get_stats()
    print("\n\n--- Crawl Session Finished ---")
    print(f"  Target Folder: {output_dir}")
    print(f"  Completed:     {stats['COMPLETED']}")
    print(f"  Failed:        {stats['FAILED']}")
    print(f"  Pending:       {stats['PENDING']}")
    
    # 9b. Write PHP routing redirection scripts in output directory
    logger.info("Writing PHP redirection routing scripts...")
    php_scripts = {
        "viewforum.php": """<?php
$f = isset($_GET['f']) ? intval($_GET['f']) : 0;
$start = isset($_GET['start']) ? intval($_GET['start']) : 0;
if ($f > 0) {
    header("Location: forum_{$f}_start_{$start}.html", true, 302);
    exit;
}
header("Location: index.html", true, 302);
exit;
""",
        "viewtopic.php": """<?php
$t = isset($_GET['t']) ? intval($_GET['t']) : 0;
$start = isset($_GET['start']) ? intval($_GET['start']) : 0;
if ($t > 0) {
    header("Location: topic_{$t}_start_{$start}.html", true, 302);
    exit;
}
header("Location: index.html", true, 302);
exit;
""",
        "profile.php": """<?php
$u = isset($_GET['u']) ? intval($_GET['u']) : 0;
if ($u > 0) {
    header("Location: profile_{$u}.html", true, 302);
    exit;
}
header("Location: index.html", true, 302);
exit;
""",
        "memberlist.php": """<?php
$start = isset($_GET['start']) ? intval($_GET['start']) : 0;
header("Location: memberlist_start_{$start}.html", true, 302);
exit;
"""
    }
    
    for filename, content in php_scripts.items():
        script_path = os.path.join(output_dir, filename)
        try:
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(content)
            logger.debug(f"Saved PHP routing script: {script_path}")
        except Exception as pe:
            logger.warning(f"Failed to write PHP routing script {filename}: {pe}")
            
    logger.info("Process finished successfully!")

def main():
    parser = argparse.ArgumentParser(
        description="Convert dynamic phpBB forums into fully static HTML archives."
    )
    
    parser.add_argument(
        "url",
        help="Base URL of the phpBB forum (e.g. https://movies.israel.net/forumnew/)"
    )
    parser.add_argument(
        "-o", "--output",
        default="./html-forum",
        help="Directory to save the static HTML and assets (default: ./html-forum)"
    )
    parser.add_argument(
        "-a", "--authenticate",
        action="store_true",
        help="Activate authenticated crawl mode (uses .env or prompts interactively)"
    )
    parser.add_argument(
        "-c", "--concurrency",
        type=int,
        default=5,
        help="Number of concurrent requests (default: 5)"
    )
    parser.add_argument(
        "-i", "--imgs",
        action="store_true",
        help="Enable downloading of images and stylesheets keeping directory structure"
    )
    parser.add_argument(
        "-f", "--forum-id",
        default=None,
        help="Restrict crawl scope to a specific sub-forum ID (e.g. 7)"
    )
    parser.add_argument(
        "--redo",
        action="store_true",
        help="Ignore previous progress, reset database and start crawl from scratch"
    )
    parser.add_argument(
        "--crawl-author-search",
        action="store_true",
        help="Enable crawling of author search results pages (inactive by default)"
    )
    parser.add_argument(
        "-m", "--max-pages",
        type=int,
        default=None,
        help="Maximum number of pages to crawl (useful for trial runs/dry-runs)"
    )
    parser.add_argument(
        "--console-log-level",
        default="WARNING",
        choices=list(LOG_LEVELS.keys()),
        help=f"Logging level for console output {list(LOG_LEVELS.keys())} (default: WARNING)"
    )
    parser.add_argument(
        "--file-log-level",
        default="INFO",
        choices=list(LOG_LEVELS.keys()),
        help=f"Logging level for file output {list(LOG_LEVELS.keys())} (default: INFO)"
    )
    
    args = parser.parse_args()
    
    setup_logging(args.console_log_level, args.file_log_level, args.output)
    
    # Run async loop
    try:
        asyncio.run(crawl_forum(args))
    except KeyboardInterrupt:
        print("\nCrawl interrupted by user. Gracefully exiting.")
        sys.exit(0)

if __name__ == "__main__":
    main()
