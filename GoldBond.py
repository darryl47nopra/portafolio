"""
GoldBondInc.com Product Scraper - SeleniumBase Version (auto-managed drivers)
- Extracts price and quantity breaks from the product page.
- Extracts per-color high-resolution images from variant swatches.
"""

from seleniumbase import SB
from bs4 import BeautifulSoup
import re
import csv
import time
import logging
from urllib.parse import urljoin, quote
from typing import List, Dict, Optional

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('goldbond_scraper.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class GoldBondScraper:
    BASE_URL = "https://goldbondinc.com"
    SEARCH_URL = f"{BASE_URL}/search?q={{sku}}&options%5Bprefix%5D=last"

    def __init__(self, headless: bool = True, timeout: int = 25):
        self.headless = headless
        self.timeout = timeout
        self.sb = None
        self.stats = {'total': 0, 'found': 0, 'not_found': 0, 'errors': 0}

    # ================================================================
    # MAIN
    # ================================================================
    def run(self, skus: List[str], debug: bool = False) -> List[Dict]:
        start_time = time.time()
        
        with SB(uc=True, incognito=True, test=False, headless=self.headless, maximize=True, locale_code="en") as sb:
            self.sb = sb
            
            logger.info("Warming up session by visiting base URL...")
            try:
                self.sb.driver.uc_open_with_reconnect(self.BASE_URL, 3)
                time.sleep(2)
            except Exception as e:
                logger.warning(f"Warm-up error: {e}")

            all_rows: List[Dict] = []
            for i, sku in enumerate(skus, 1):
                logger.info(f"\n[{i}/{len(skus)}] Processing SKU: {sku}")
                try:
                    rows = self.process_sku(sku, debug)
                    all_rows.extend(rows)
                except Exception as e:
                    logger.error(f"  ✗ Unexpected error processing {sku}: {e}", exc_info=debug)
                    self.stats["errors"] += 1
                time.sleep(1)

            elapsed = time.time() - start_time
            self._log_summary(elapsed)
            return all_rows

    # ================================================================
    # NAVIGATION & SEARCH
    # ================================================================
    def find_product_url(self, base_sku: str, debug: bool = False) -> Optional[str]:
        search_url = self.SEARCH_URL.format(sku=quote(base_sku))
        if debug:
            logger.info(f"  Searching URL: {search_url}")

        try:
            self.sb.driver.uc_open_with_reconnect(search_url, 2)
            if not self.wait_for_element('div.product-list', timeout=self.timeout):
                logger.warning(f"  Search results did not load for '{base_sku}'.")
                return None
            
            soup = BeautifulSoup(self.sb.get_page_source(), 'html.parser')
            
            # The first product block on the search results page is the best match.
            product_block = soup.select_one('div.product-list .product-block')
            if not product_block:
                logger.warning(f"  No product blocks found for '{base_sku}'.")
                return None

            link_tag = product_block.find('a', class_='title')
            if link_tag and link_tag.get('href'):
                product_url = urljoin(self.BASE_URL, link_tag['href'])
                if debug:
                    logger.info(f"  ✓ Found product URL: {product_url}")
                return product_url

            logger.warning(f"  Could not extract product URL from the first block for '{base_sku}'.")
            return None

        except Exception as e:
            logger.error(f"  Error searching for {base_sku}: {e}")
            return None

    def wait_for_element(self, selector: str, timeout: Optional[int] = None) -> bool:
        """Wait for an element to be present on the page."""
        timeout = timeout or self.timeout
        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                if self.sb.is_element_present(selector):
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        return False

    # ================================================================
    # PRODUCT PAGE PARSING
    # ================================================================
    def parse_product_page(self, url: str, base_sku: str, debug: bool = False) -> Optional[Dict]:
        if debug:
            logger.info(f"  Parsing product page: {url}")
        try:
            self.sb.driver.uc_open_with_reconnect(url, 2)
            if not self.wait_for_element('h2.product-title', timeout=self.timeout):
                logger.error(f"  Product page did not load correctly for {url}")
                return None
            
            time.sleep(1) # Allow JS to initialize swatches
            soup = BeautifulSoup(self.sb.get_page_source(), 'html.parser')

            # --- Extract Primary Data ---
            title_element = soup.find('h2', class_='product-title')
            full_title = title_element.get_text(strip=True) if title_element else "N/A"
            
            # SKU is the part of the title before " - "
            sku = full_title.split(" - ")[0].strip() if " - " in full_title else base_sku

            # --- Extract Prices and Quantities from the Pricing Table ---
            prices, quantities = [], []
            price_table = soup.find('table', class_='catalog_price_breaks__table')
            if price_table:
                # Find the row with quantities
                qty_row = price_table.find('tr', class_='qty_tr')
                if qty_row:
                    # Find all 'td' tags, skipping hidden ones
                    for td in qty_row.find_all('td', style=lambda s: s and 'display:none' in s):
                        td.decompose() # remove hidden cells
                    quantities = [td.get_text(strip=True) for td in qty_row.find_all('td')]

                # Find the row with prices
                price_row = price_table.find('tr', class_='prices_tr')
                if price_row:
                    for td in price_row.find_all('td', style=lambda s: s and 'display:none' in s):
                        td.decompose()
                    # Extract numeric price from the text (e.g., "$0.30 D" -> "0.30")
                    prices = [re.sub(r'[^\d.]', '', td.get_text(strip=True)) for td in price_row.find_all('td')]

            if not prices or not quantities:
                logger.warning(f"  Could not extract price/quantity table for {sku}.")
            
            # --- Extract Colors and their specific images ---
            variant_data = []
            swatch_list = soup.find('ul', class_='rounded-swatch-list')
            if swatch_list:
                for swatch in swatch_list.find_all('button', class_='rounded-swatch'):
                    color_name = swatch.get('data-label')
                    # The 'data-fallback-image' contains the high-res URL for that color
                    image_url = swatch.get('data-fallback-image')
                    
                    if color_name and image_url:
                        # Clean up the image URL (remove size params for full res)
                        image_url = re.sub(r'\?crop=.*', '', image_url)
                        variant_data.append({'name': color_name.strip(), 'image_url': image_url})
            
            if not variant_data:
                # Fallback for single-variant products with no swatches
                variant_data = [{"name": "N/A", "image_url": ""}]
                # Try to get the main product image as a fallback
                main_image = soup.select_one('.product-media.slick-current img')
                if main_image:
                    src = main_image.get('data-lazy-src') or main_image.get('src')
                    if src:
                        variant_data[0]['image_url'] = src.split('?')[0]

            return {
                "base_sku": base_sku,
                "sku": sku,
                "description": full_title,
                "url": url,
                "prices": prices,
                "quantities": quantities,
                "variants": variant_data,
            }
        except Exception as e:
            logger.error(f"  Error parsing product page {url}: {e}", exc_info=debug)
            return None

    # ================================================================
    # PROCESS & EXPORT
    # ================================================================
    def process_sku(self, base_sku: str, debug: bool = False) -> List[Dict]:
        self.stats['total'] += 1
        
        product_url = self.find_product_url(base_sku, debug)
        if not product_url:
            self.stats['not_found'] += 1
            logger.warning(f"  Could not find a valid product URL for '{base_sku}'.")
            return []

        data = self.parse_product_page(product_url, base_sku, debug)
        if not data:
            self.stats['errors'] += 1
            return []

        rows = []
        comment = ""
        if len(data["prices"]) != len(data["quantities"]):
            comment = f"Price/qty mismatch: {len(data['prices'])}P/{len(data['quantities'])}Q"
        if not data["prices"]:
            comment = (comment + "; " if comment else "") + "No prices found"
        if not data["quantities"]:
            comment = (comment + "; " if comment else "") + "No quantities found"

        for variant in data.get("variants", []):
            rows.append({
                "base_sku": data["base_sku"],
                "sku": data["sku"],
                "color_name": variant.get("name", "N/A"),
                "description": data["description"],
                "url": data["url"],
                "image_url": variant.get("image_url", ""),
                "prices": data["prices"],
                "quantities": data["quantities"],
                "comment": comment
            })

        self.stats['found'] += len(rows)
        if debug:
            logger.info(f"  ✓ Extracted {len(rows)} row(s) for {base_sku}.")
        return rows

    def save_csv(self, rows: List[Dict], filename: str = 'goldbond_output.csv'):
        if not rows:
            logger.warning("No data to save to CSV.")
            return
        
        headers = ["BaseSKU", "SKU", "Color", "Description", "URL", "ImageURL", "Comment",
                   "P1", "Q1", "P2", "Q2", "P3", "Q3", "P4", "Q4", "P5", "Q5", "P6", "Q6"]
        
        with open(filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for data in rows:
                writer.writerow(self._format_row(data))
        logger.info(f"Successfully saved data to {filename}")

    def _format_row(self, data: Dict) -> List[str]:
        prices = list(data.get("prices", []))
        quantities = list(data.get("quantities", []))
        
        while len(prices) < 6:
            prices.append("")
        while len(quantities) < 6:
            quantities.append("")

        row = [
            data.get("base_sku", ""), data.get("sku", ""), data.get("color_name", ""),
            data.get("description", ""), data.get("url", ""), data.get("image_url", ""),
            data.get("comment", "")
        ]
        
        for i in range(6):
            row.append(str(prices[i]) if prices[i] != "" else "")
            row.append(str(quantities[i]) if quantities[i] != "" else "")
            
        return row

    def _log_summary(self, elapsed: float):
        logger.info("=" * 60)
        logger.info("SCRAPER SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Total SKUs Processed: {self.stats['total']}")
        logger.info(f"✅ Rows Created: {self.stats['found']}")
        logger.info(f"❌ SKUs Not Found: {self.stats['not_found']}")
        logger.info(f"⚠️  Errors: {self.stats['errors']}")
        logger.info(f"⏱️  Total Time: {elapsed:.2f}s")
        if self.stats['total']:
            logger.info(f"📊 Avg Time/SKU: {elapsed / self.stats['total']:.2f}s")
        logger.info("=" * 60)


def main():
    SKUS = [
        "GOGREEN", "1011", "1016", "BLT", "DEVON", "314T", "BODEGA",
        "234T", "KONA", "MAMMOTH", "MAMMOTH-s", "TREKKER",
        "STIR", "WBNOTEBOOK"
    ]

    scraper = GoldBondScraper(headless=True, timeout=25)

    try:
        results = scraper.run(SKUS, debug=True)
        scraper.save_csv(results, "goldbond_output.csv")

        print("\n" + "=" * 80)
        print(f"Scraping finished. Total rows generated: {len(results)}")
        print(f"Sample of extracted data:")
        for i, r in enumerate(results[:15]):
            price_display = r.get('prices', ['N/A'])[0] if r.get('prices') else 'N/A'
            print(f"  {i+1}. SKU: {r['sku']:<10} | Color: {r['color_name']:<20} | Price: {price_display:<6} | Image: ...{r['image_url'][-30:]}")
        
        if len(results) > 15:
            print(f"  ... and {len(results) - 15} more rows.")
        
        print(f"\nFull output saved to 'goldbond_output.csv'")
        print("=" * 80)

    except Exception as e:
        logger.error(f"A fatal error occurred in main execution: {e}", exc_info=True)
        raise

if __name__ == "__main__":
    main()