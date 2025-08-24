import asyncio
import json
from pathlib import Path
from datetime import datetime
from urllib.parse import urljoin
from playwright.async_api import async_playwright, Page, BrowserContext, TimeoutError as PlaywrightTimeoutError
from bs4 import BeautifulSoup

# ==============================================================================
#  PART 1: ADVANCED PARSING LOGIC (from previous step)
# ==============================================================================


def parse_ft_article_html(html_content: str, article_url: str):
    # This function remains the same as our previous amazing version.
    print(f"  -> Parsing detailed data for: {article_url}")
    soup = BeautifulSoup(html_content, 'html.parser')
    article_data = {
        'url': article_url, 'primary_topic': None, 'title': None, 'standfirst': None,
        'authors': [], 'publication_date': None, 'body_text': None, 'mentioned_topics': [],
        'images': [], 'embedded_visuals': [], 'links_in_article': []
    }
    try:
        article_data['primary_topic'] = soup.select_one(
            'a.o-topper__topic').text.strip()
    except AttributeError:
        pass
    try:
        article_data['title'] = soup.select_one(
            'h1.o-topper__headline .headline__text').text.strip()
    except AttributeError:
        pass
    try:
        article_data['standfirst'] = soup.select_one(
            'div.o-topper__standfirst').text.strip()
    except AttributeError:
        pass
    try:
        authors_elements = soup.select(
            'a.o3-editorial-typography-byline-author')
        article_data['authors'] = [author.text.strip()
                                   for author in authors_elements]
    except AttributeError:
        pass
    try:
        time_element = soup.select_one('time.article-info__timestamp')
        article_data['publication_date'] = time_element['datetime']
    except (AttributeError, KeyError):
        pass
    article_body_div = soup.select_one('article#article-body')
    if article_body_div:
        paragraphs = [p.text.strip() for p in article_body_div.find_all('p')]
        article_data['body_text'] = '\n\n'.join(paragraphs)
        for link in article_body_div.find_all('a', href=True):
            absolute_url = urljoin(article_url, link['href'])
            article_data['links_in_article'].append(
                {'text': link.text.strip(), 'url': absolute_url})
    for figure in soup.select('figure.n-content-image'):
        image_info = {'url': None, 'caption': None}
        img_tag = figure.find('img')
        if img_tag and img_tag.get('src'):
            image_info['url'] = img_tag['src']
        caption_tag = figure.find('figcaption')
        if caption_tag:
            image_info['caption'] = caption_tag.text.strip()
        if image_info['url']:
            article_data['images'].append(image_info)
    for embed in soup.select('div.flourish-embed'):
        iframe = embed.find('iframe')
        if iframe and iframe.get('src'):
            article_data['embedded_visuals'].append(
                {'type': 'flourish', 'src': iframe['src']})
    try:
        topic_elements = soup.select(
            'div.concept-list a.concept-list__concept')
        for topic in topic_elements:
            article_data['mentioned_topics'].append(
                {'topic': topic.text.strip(), 'url': urljoin(article_url, topic['href'])})
    except AttributeError:
        pass
    return article_data

# ==============================================================================
#  PART 2: REFACTORED ARTICLE SCRAPER
# ==============================================================================


async def scrape_single_article(context: BrowserContext, url: str):
    """
    Scrapes a single article using a new page from an existing browser context.
    This is much more efficient than launching a new browser for each article.
    """
    page = None
    try:
        page = await context.new_page()
        await page.goto(url, wait_until='domcontentloaded', timeout=60000)

        article_body_selector = 'article#article-body'
        await page.wait_for_selector(article_body_selector, state='visible', timeout=20000)

        html_content = await page.content()
        structured_data = parse_ft_article_html(html_content, url)
        return structured_data
    except Exception as e:
        print(f"  -> FAILED to scrape article {url}. Reason: {e}")
        return None
    finally:
        if page:
            await page.close()

# ==============================================================================
#  PART 3: NEW CRAWLER LOGIC
# ==============================================================================


async def get_navigation_links(page: Page):
    """Parses the main navigation menu to find all sub-category links."""
    print("Discovering site structure from navigation menu...")
    base_url = "https://www.ft.com"
    await page.goto(base_url, wait_until='domcontentloaded')
    html = await page.content()
    soup = BeautifulSoup(html, 'html.parser')

    nav_structure = []
    # Find all top-level navigation items
    nav_items = soup.select('li.o-header__nav-item')

    for item in nav_items:
        main_menu_link = item.select_one('a.o-header__nav-link--primary')
        if not main_menu_link:
            continue

        main_menu_name = main_menu_link.text.strip()

        # Find sub-menu links within the mega menu of this item
        submenu_links = item.select('a.o-header__mega-link')
        if submenu_links:
            for sub_link in submenu_links:
                # We only want actual section links, not "Most Read" article links
                if "/content/" not in sub_link['href']:
                    nav_structure.append({
                        'menu': main_menu_name,
                        'submenu_name': sub_link.text.strip(),
                        'submenu_url': urljoin(base_url, sub_link['href'])
                    })
        # Handle menu items with no dropdown (like 'Climate')
        else:
            nav_structure.append({
                'menu': main_menu_name,
                'submenu_name': main_menu_name,  # It's its own submenu
                'submenu_url': urljoin(base_url, main_menu_link['href'])
            })

    print(f"Discovered {len(nav_structure)} sub-category links to crawl.")
    return nav_structure


async def get_todays_article_links(page: Page, category_url: str):
    """From a category page, find all article links published today."""
    print(f"\nCrawling category: {category_url}")
    try:
        await page.goto(category_url, wait_until='domcontentloaded', timeout=60000)
        html = await page.content()
        soup = BeautifulSoup(html, 'html.parser')

        # This will be our filter. Note: For a real-time script, use datetime.now()
        # Using the date from your prompt context to ensure it works with the provided HTML
        today_str = "2025-08-24"
        # today_str = datetime.now().strftime('%Y-%m-%d') # Use this line for a live script

        todays_links = set()  # Use a set to avoid duplicate links

        # Find all list items that contain a date element
        article_cards = soup.select('li.o-teaser-collection__item.o-grid-row')

        for card in article_cards:
            time_tag = card.select_one('time[datetime]')
            if time_tag and time_tag['datetime'].startswith(today_str):
                link_tag = card.select_one('a.js-teaser-heading-link')
                if link_tag and link_tag['href'].startswith('/content/'):
                    full_url = urljoin(category_url, link_tag['href'])
                    todays_links.add(full_url)

        print(f" -> Found {len(todays_links)} articles from today.")
        return list(todays_links)

    except Exception as e:
        print(f" -> FAILED to crawl category {category_url}. Reason: {e}")
        return []

# ==============================================================================
#  PART 4: MAIN ORCHESTRATOR
# ==============================================================================


async def main():
    """Main function to orchestrate the entire crawling and scraping process."""

    script_dir = Path(__file__).parent
    extension_path = script_dir / 'extensions' / \
        'bypass-paywalls-chrome-clean-master'
    user_data_dir = script_dir / 'chrome_user_data'

    if not extension_path.exists():
        print(
            f"FATAL ERROR: Extension directory not found at '{extension_path}'")
        return

    all_scraped_articles = []

    async with async_playwright() as p:
        print("Launching browser with persistent context...")
        context = await p.chromium.launch_persistent_context(
            user_data_dir,
            headless=False,
            args=[
                f'--disable-extensions-except={extension_path}', f'--load-extension={extension_path}']
        )

        page = context.pages[0] if context.pages else await context.new_page()
        print("Waiting for 3 seconds to allow the extension to initialize...")
        await page.wait_for_timeout(3000)

        # 1. Discover all the category and sub-category links
        navigation_links = await get_navigation_links(page)

        # Optional: Limit the number of categories to crawl for a quick test
        # navigation_links = navigation_links[:3]

        # 2. Crawl each sub-category page to find today's articles
        all_article_urls_to_scrape = set()
        for nav_item in navigation_links:
            todays_links = await get_todays_article_links(page, nav_item['submenu_url'])
            for link in todays_links:
                all_article_urls_to_scrape.add(link)

        print(
            f"\nFound a total of {len(all_article_urls_to_scrape)} unique articles from today to scrape.")

        # 3. Scrape each unique article link
        for i, article_url in enumerate(all_article_urls_to_scrape, 1):
            print(
                f"\n--- Scraping article {i}/{len(all_article_urls_to_scrape)} ---")
            article_data = await scrape_single_article(context, article_url)
            if article_data:
                all_scraped_articles.append(article_data)

        await context.close()

    # 4. Save all collected data to a single file
    if all_scraped_articles:
        file_name = f"ft_articles_{datetime.now().strftime('%Y-%m-%d')}.json"
        with open(file_name, "w", encoding="utf-8") as f:
            json.dump(all_scraped_articles, f, indent=4, ensure_ascii=False)
        print(
            f"\n✅ All tasks complete. Scraped {len(all_scraped_articles)} articles. Data saved to '{file_name}'")
    else:
        print("\n❌ Process finished, but no articles were scraped. Please check logs.")

if __name__ == "__main__":
    asyncio.run(main())
