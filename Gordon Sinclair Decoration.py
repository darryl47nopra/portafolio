"""
Gordon Sinclair Product Decoration Scraper
Extracts decoration methods, imprint options, setup fees, and personalization data
from gordonsinclair.com product pages.
"""

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from bs4 import BeautifulSoup
import re
import csv
import time
import logging
import os
from typing import List, Dict, Optional, Any

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('gordonsinclair_scraper.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class GordonSinclairDecorationScraper:
    """Scraper for gordonsinclair.com product decoration and imprint information"""

    BASE_URL = "https://gordonsinclair.com"

    def __init__(self, driver_path: Optional[str] = None, headless: bool = True, timeout: int = 20):
        """
        Initialize the scraper.

        Args:
            driver_path: Optional path to ChromeDriver executable.
            headless:    Run browser in headless mode.
            timeout:     Page load timeout in seconds.
        """
        self.driver_path = driver_path
        self.headless = headless
        self.timeout = timeout
        self.driver = None
        self.wait = None
        self.stats = {'total': 0, 'found': 0, 'not_found': 0, 'errors': 0}

    def setup_driver(self) -> None:
        """Initialize the WebDriver with automatic fallback handling."""
        common_args = [
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--window-size=1920,1080",
            "--disable-extensions",
            "--disable-notifications",
            "--disable-popup-blocking",
            "--disable-blink-features=AutomationControlled",
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        ]

        last_error = None

        if self.driver_path:
            if not os.path.isfile(self.driver_path):
                logger.warning(f"Provided driver_path does not exist: {self.driver_path}")
                logger.warning("Falling back to Selenium Manager auto-download...")
            else:
                try:
                    options = webdriver.ChromeOptions()
                    if self.headless:
                        options.add_argument("--headless=new")
                    for arg in common_args:
                        options.add_argument(arg)

                    service = Service(self.driver_path)
                    self.driver = webdriver.Chrome(service=service, options=options)
                    self.wait = WebDriverWait(self.driver, self.timeout)
                    logger.info(f"✓ Chrome WebDriver initialized using path: {self.driver_path}")
                    return
                except Exception as e:
                    logger.warning(f"Chrome with explicit path failed: {e}")
                    last_error = e

        try:
            options = webdriver.ChromeOptions()
            if self.headless:
                options.add_argument("--headless=new")
            for arg in common_args:
                options.add_argument(arg)

            self.driver = webdriver.Chrome(options=options)
            self.wait = WebDriverWait(self.driver, self.timeout)
            logger.info("✓ Chrome WebDriver initialized via Selenium Manager (auto-download)")
            return
        except Exception as e:
            logger.warning(f"Chrome via Selenium Manager failed: {e}")
            last_error = e

        try:
            options = webdriver.EdgeOptions()
            if self.headless:
                options.add_argument("--headless=new")
            for arg in common_args:
                options.add_argument(arg)

            self.driver = webdriver.Edge(options=options)
            self.wait = WebDriverWait(self.driver, self.timeout)
            logger.info("✓ Edge WebDriver initialized via Selenium Manager (fallback)")
            return
        except Exception as e:
            logger.warning(f"Edge via Selenium Manager failed: {e}")
            last_error = e

        logger.error("=" * 60)
        logger.error("FAILED TO INITIALIZE ANY WEBDRIVER")
        logger.error("=" * 60)
        logger.error(f"Last error: {last_error}")
        raise RuntimeError(f"Could not initialize any WebDriver. Last error: {last_error}")

    def wait_for_page_ready(self, timeout: int = None) -> bool:
        """Wait for the page to be fully loaded."""
        if timeout is None:
            timeout = self.timeout

        try:
            WebDriverWait(self.driver, timeout).until(
                lambda driver: driver.execute_script("return document.readyState") == "complete"
            )
            # Wait for the dynamic imprint table to be present
            try:
                WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((By.ID, "imprintTable"))
                )
                logger.info("  Imprint table found.")
            except TimeoutException:
                logger.warning("  Imprint table not found within timeout. It may not exist for this product.")
            
            time.sleep(1)  # Small delay for final rendering
            return True
        except TimeoutException:
            return False

    def _clean_text(self, text: str) -> str:
        """Clean up text by removing extra whitespace and newlines."""
        if not text:
            return ""
        text = re.sub(r'\s+', ' ', text)
        text = text.strip()
        return text

    def get_product_info(self, soup: BeautifulSoup) -> Dict[str, str]:
        """Extract product title and SKU."""
        info = {'title': '', 'sku': ''}

        title_tag = soup.find('h1', class_='product-page-info__title')
        if title_tag:
            info['title'] = self._clean_text(title_tag.get_text())

        sku_tag = soup.find('div', class_='product-page-info__details')
        if sku_tag:
            sku_text = sku_tag.find('sup')
            if sku_text:
                info['sku'] = self._clean_text(sku_text.get_text().replace('SKU:', '').strip())

        return info

    def get_colors(self, soup: BeautifulSoup) -> str:
        """Extract available colors from the product options."""
        colors = []
        color_options = soup.select('.product-options__section[data-property="color"] .product-options__value')
        if color_options:
            for option in color_options:
                # The color name is in the 'data-value' or the text content itself
                color_name = option.get('data-value') or option.get_text(strip=True)
                if color_name:
                    colors.append(color_name.capitalize())
        return ', '.join(colors)

    def get_decoration_data(self, soup: BeautifulSoup) -> Dict[str, Dict[str, str]]:
        """Parse the main imprint table and extract charges."""
        charges = {}
        table = soup.find('table', id='imprintTable')

        if not table:
            return charges

        headers = []
        header_row = table.find('thead')
        if header_row:
            header_cells = header_row.find_all('th')
            headers = [self._clean_text(cell.get_text()) for cell in header_cells]

        # The first header is empty, so we skip it. The rest are decoration methods.
        decoration_methods = headers[1:]

        rows = table.find('tbody').find_all('tr')
        for row in rows:
            cells = row.find_all('td')
            if not cells or len(cells) < 2:
                continue

            row_label = self._clean_text(cells[0].get_text())
            # Normalize row label for matching
            row_key = row_label.lower().replace(' charge', '').replace(' ', '_').strip(':')

            # Iterate through each decoration method column
            for i, method in enumerate(decoration_methods):
                if method not in charges:
                    charges[method] = {}

                # Cells in the table body start from index 1 for the first method
                cell_index = i + 1
                if cell_index < len(cells):
                    cell_value = self._clean_text(cells[cell_index].get_text())
                    
                    # For comments, we might want the raw HTML for line breaks if needed
                    if row_key == 'disclaimer':
                         cell_value = cells[cell_index].get_text(separator=' ', strip=True)

                    charges[method][row_key] = cell_value
        
        return charges

    def process_product(self, url: str, debug: bool = False) -> List[Dict]:
        """Process a single product URL."""
        self.stats['total'] += 1

        if debug:
            logger.info(f"\nProcessing: {url}")
            logger.info("-" * 50)

        try:
            self.driver.get(url)
            page_ready = self.wait_for_page_ready()
            if not page_ready:
                logger.warning(f"  Page load timeout: {url}")
                self.stats['errors'] += 1
                return []

            soup = BeautifulSoup(self.driver.page_source, "html.parser")

            product_info = self.get_product_info(soup)
            sku = product_info.get('sku', '')
            title = product_info.get('title', '')
            colors = self.get_colors(soup)
            decoration_data = self.get_decoration_data(soup)

            if debug:
                logger.info(f"  Title: {title}, SKU: {sku}")
                logger.info(f"  Colors: {colors}")

            results = []
            if not decoration_data:
                logger.warning(f"  No decoration data found for {url}")
                self.stats['not_found'] += 1
                # Still create a row with basic info
                row = {
                    'base_url': url,
                    'title': title,
                    'sku': sku,
                    'color_name': colors,
                    'decoration_method': 'N/A',
                }
                results.append(row)
            else:
                for method, data in decoration_data.items():
                    row = {
                        'base_url': url,
                        'title': title,
                        'sku': sku,
                        'color_name': colors,
                        'decoration_method': method,
                        'setup_charge': data.get('setup', ''),
                        'first_run_charge': data.get('first_run', ''),
                        'additional_run_charge': data.get('additional_run', ''),
                        'production_time': data.get('production_time', ''),
                        'decoration_locations': data.get('decoration_locations', ''),
                        'maximum_colors_per_location': data.get('maximum_colors_per_location', ''),
                        'imprint_template': data.get('imprint_template', ''),
                        'disclaimer': data.get('disclaimer', ''),
                    }
                    results.append(row)

            if results:
                self.stats['found'] += len(results)
                if debug:
                    logger.info(f"  ✓ Found {len(results)} decoration method rows")
            else:
                self.stats['not_found'] += 1
                if debug:
                    logger.info(f"  ✗ No decoration data extracted")

            return results

        except Exception as e:
            logger.error(f"  Error processing {url}: {e}", exc_info=debug)
            self.stats['errors'] += 1
            return []

    def run(self, urls: List[str], debug: bool = False) -> List[Dict]:
        """Run the scraper for a list of URLs."""
        start_time = time.time()
        all_rows = []

        try:
            self.setup_driver()

            for i, url in enumerate(urls, 1):
                logger.info(f"Processing {i}/{len(urls)}: {url}")
                rows = self.process_product(url, debug)
                all_rows.extend(rows)
                time.sleep(2)  # Delay between requests

            self._save_results(all_rows)
            elapsed = time.time() - start_time
            self._log_summary(elapsed)
            return all_rows

        except Exception as e:
            logger.error(f"Scraper error: {e}")
            raise
        finally:
            self.cleanup()

    def _save_results(self, rows: List[Dict], filename: str = 'gordonsinclair_decoration_data.csv') -> None:
        """Save results to CSV."""
        if not rows:
            logger.warning("No data to save")
            return

        headers = [
            'base_url', 'title', 'sku', 'color_name', 'decoration_method',
            'setup_charge', 'first_run_charge', 'additional_run_charge',
            'production_time', 'decoration_locations', 'maximum_colors_per_location',
            'imprint_template', 'disclaimer'
        ]

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=headers, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(rows)
            logger.info(f"Results saved to {filename}")
        except Exception as e:
            logger.error(f"Error saving results: {e}")

    def _log_summary(self, elapsed: float) -> None:
        """Log summary statistics."""
        total = self.stats['total']
        found = self.stats['found']
        not_found = self.stats['not_found']
        errors = self.stats['errors']

        logger.info("=" * 60)
        logger.info("SCRAPER SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Total URLs processed: {total}")
        logger.info(f"✅ Found: {found} decoration rows")
        logger.info(f"❌ Not found: {not_found}")
        logger.info(f"⚠️  Errors: {errors}")
        logger.info(f"⏱️  Time: {elapsed:.2f} seconds")
        if total > 0:
            logger.info(f"📊 Avg time per URL: {elapsed/total:.2f} seconds")
        logger.info("=" * 60)

    def cleanup(self) -> None:
        """Clean up resources."""
        if self.driver:
            try:
                self.driver.quit()
                logger.info("WebDriver closed")
            except Exception as e:
                logger.warning(f"Error closing WebDriver: {e}")

def main():
    """Main entry point."""
    DRIVER_PATH = None  # Set to None for auto-management

    URLS = [
        "https://gordonsinclair.com/products/rfid-i-wallet",
        "https://gordonsinclair.com/products/earth-tumbler",
        "https://gordonsinclair.com/products/bamboo-bento-lunch-set-with-eco-cutlery-and-straw",
        "https://gordonsinclair.com/products/trace-carry-meets",
        "https://gordonsinclair.com/products/trace-carry-flips",
        "https://gordonsinclair.com/products/silicone-glass-bottle-rectangle-cutouts-1",
        "https://gordonsinclair.com/products/greenvoyage-travel-organizers",
        "https://gordonsinclair.com/products/trace-carry-mini",
        "https://gordonsinclair.com/products/trace-carry-shops",
        "https://gordonsinclair.com/products/trace-carry-commutes",
        "https://gordonsinclair.com/products/trace-carry-eats",
        "https://gordonsinclair.com/products/16-oz-chill-party-cup",
        "https://gordonsinclair.com/products/16-oz-sports-chill-party-cup",
        "https://gordonsinclair.com/products/corky-coffee-gift-set-a",
        "https://gordonsinclair.com/products/silicone-glass-bottle-round-cutouts-1",
        "https://gordonsinclair.com/products/xpand-recycled-usb-hub",
        "https://gordonsinclair.com/products/veranda-bottle",
        "https://gordonsinclair.com/products/ecosip",
        "https://gordonsinclair.com/products/kraver",
        "https://gordonsinclair.com/products/legrande",
        "https://gordonsinclair.com/products/king-kut",
        "https://gordonsinclair.com/products/taverna",
        "https://gordonsinclair.com/products/slique",
        "https://gordonsinclair.com/products/bux",
        "https://gordonsinclair.com/products/24-oz-bux-tumbler-metallic",
        "https://gordonsinclair.com/products/ecofusion",
        "https://gordonsinclair.com/products/bently",
        "https://gordonsinclair.com/products/ecopatriot",
        "https://gordonsinclair.com/products/phone-cleaner",
        "https://gordonsinclair.com/products/chilano",
        "https://gordonsinclair.com/products/joey?variant=40940574900422",
        "https://gordonsinclair.com/products/joey?variant=40940574998726",
        "https://gordonsinclair.com/products/joey?variant=40940575064262",
        "https://gordonsinclair.com/products/joey?variant=40940575031494",
        "https://gordonsinclair.com/products/joey-gift-set-f",
        "https://gordonsinclair.com/products/taurus",
        "https://gordonsinclair.com/products/voyager",
        "https://gordonsinclair.com/products/landlock",
        "https://gordonsinclair.com/products/tbag",
        "https://gordonsinclair.com/products/big-joe?variant=41174639411398",
        "https://gordonsinclair.com/products/big-joe?variant=41174639476934",
        "https://gordonsinclair.com/products/big-joe?variant=41174639444166",
    ]

    scraper = GordonSinclairDecorationScraper(
        driver_path=DRIVER_PATH,
        headless=True,
        timeout=20
    )

    try:
        results = scraper.run(URLS, debug=True)
        logger.info(f"Scraping complete. Found {len(results)} total rows.")
    except Exception as e:
        logger.error(f"Main execution error: {e}")
        if scraper:
            scraper.cleanup()
        raise


if __name__ == "__main__":
    main()