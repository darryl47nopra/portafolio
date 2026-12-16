"""
AAkron Line Product Decoration Scraper
Extracts decoration methods, imprint options, setup fees, and personalization data
from aakronline.com product pages.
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
from urllib.parse import urljoin
from typing import List, Dict, Optional, Any, Tuple

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('aakron_scraper.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class AAKronDecorationScraper:
    """Scraper for aakronline.com product decoration and imprint information"""

    BASE_URL = "https://www.aakronline.com"

    def __init__(self, driver_path: Optional[str] = None, headless: bool = True, timeout: int = 20):
        """
        Initialize the scraper.

        Args:
            driver_path: Optional path to ChromeDriver executable.
                        If None, Selenium will auto-manage the driver (recommended for Selenium 4.6+).
            headless:    Run browser in headless mode.
            timeout:     Page load timeout in seconds.
        """
        self.driver_path = driver_path
        self.headless = headless
        self.timeout = timeout
        self.driver = None
        self.wait = None
        self.results = []
        self.stats = {'total': 0, 'found': 0, 'not_found': 0, 'errors': 0}

    def setup_driver(self) -> None:
        """Initialize the WebDriver with automatic fallback handling."""
        # Common args shared across browsers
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

        # --- Attempt 1: Chrome with explicit driver_path (if provided and valid) ---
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

        # --- Attempt 2: Chrome with Selenium Manager (auto-download) ---
        try:
            options = webdriver.ChromeOptions()
            if self.headless:
                options.add_argument("--headless=new")
            for arg in common_args:
                options.add_argument(arg)

            # No Service() -> Selenium Manager handles the driver
            self.driver = webdriver.Chrome(options=options)
            self.wait = WebDriverWait(self.driver, self.timeout)
            logger.info("✓ Chrome WebDriver initialized via Selenium Manager (auto-download)")
            return
        except Exception as e:
            logger.warning(f"Chrome via Selenium Manager failed: {e}")
            last_error = e

        # --- Attempt 3: Microsoft Edge with Selenium Manager (fallback) ---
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

        # --- All attempts failed ---
        logger.error("=" * 60)
        logger.error("FAILED TO INITIALIZE ANY WEBDRIVER")
        logger.error("=" * 60)
        logger.error("Troubleshooting steps:")
        logger.error("1. Make sure Google Chrome is installed: https://www.google.com/chrome/")
        logger.error("2. Upgrade Selenium: pip install --upgrade selenium")
        logger.error("3. If you want to use a manual driver, download it from:")
        logger.error("   https://googlechromelabs.github.io/chrome-for-testing/")
        logger.error("   and set DRIVER_PATH in main() to the correct .exe location.")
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
            # Additional wait for dynamic content
            time.sleep(1)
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

    def _extract_price(self, text: str) -> str:
        """Extract price from text."""
        if not text:
            return ""

        # Look for USD $XX.XX pattern with (G) or (C) suffix
        price_match = re.search(r'\$([\d,]+\.?\d*)\s*\(([GC])\)', text)
        if price_match:
            return f"${price_match.group(1)} ({price_match.group(2)})"

        # Look for $XX.XX pattern
        price_match = re.search(r'\$([\d,]+\.?\d*)', text)
        if price_match:
            return f"${price_match.group(1)}"

        return ""

    def get_product_info(self, soup: BeautifulSoup) -> Dict[str, str]:
        """Extract product title, item number, and colors."""
        info = {
            'title': '',
            'sku': '',
            'colors': '',
            'description': ''
        }

        # Get product title
        title_h1 = soup.find('h1', class_='product-title')
        if title_h1:
            info['title'] = self._clean_text(title_h1.get_text())

        # Get SKU/Item number
        item_div = soup.find('div', class_='product-icons-itemcod')
        if item_div:
            sku_text = item_div.get_text(strip=True)
            # Extract item number after #
            sku_match = re.search(r'Item\s*#\s*(\S+)', sku_text)
            if sku_match:
                info['sku'] = sku_match.group(1)
            else:
                info['sku'] = self._clean_text(sku_text.replace('Item #', '').strip())

        return info

    def get_colors(self, soup: BeautifulSoup) -> str:
        """Extract available colors from the product details table."""
        colors = ""

        # Look for the colors row in product details
        tables = soup.find_all('table', class_='table')
        for table in tables:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all('td')
                if len(cells) >= 2:
                    header = self._clean_text(cells[0].get_text())
                    if 'Colors:' in header or 'colors:' in header.lower():
                        colors = self._clean_text(cells[1].get_text())
                        break

        return colors

    def get_imprint_options(self, soup: BeautifulSoup) -> List[str]:
        """Extract imprint options (e.g., '1 Color', 'Full Color') from the page."""
        options = []

        # Look for imprint options list
        imprint_list = soup.find('ul', class_='imprint-options-list')
        if imprint_list:
            links = imprint_list.find_all('a')
            for link in links:
                text = self._clean_text(link.get_text())
                if text and text.lower() not in ['imprint options', 'full color', '1 color']:
                    options.append(text)
                elif text:
                    options.append(text)

        # Remove duplicates while preserving order
        seen = set()
        unique_options = []
        for opt in options:
            if opt.lower() not in seen:
                seen.add(opt.lower())
                unique_options.append(opt)

        return unique_options if unique_options else ['1 Color']

    def get_decoration_methods(self, soup: BeautifulSoup) -> List[str]:
        """Extract decoration methods from the page."""
        methods = []

        # Check for imprint options which indicate decoration methods
        imprint_list = soup.find('ul', class_='imprint-options-list')
        if imprint_list:
            links = imprint_list.find_all('a')
            for link in links:
                text = self._clean_text(link.get_text())
                if text:
                    methods.append(text)

        # If no methods found, check for decoration method indicators
        if not methods:
            # Look for common decoration method text
            page_text = soup.get_text()
            if 'silk-screened' in page_text.lower() or 'silkscreen' in page_text.lower():
                methods.append('1 Color')
            if 'full color' in page_text.lower() or 'digital' in page_text.lower():
                methods.append('Full Color')

        return list(set(methods)) if methods else ['1 Color']

    def parse_charges_table(self, soup: BeautifulSoup) -> Dict[str, Dict[str, str]]:
        """Parse all charge-related tables and extract charges."""
        charges = {}

        # Find all tables in the page
        tables = soup.find_all('table', class_='table')

        for table in tables:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all('td')
                if len(cells) >= 2:
                    label = self._clean_text(cells[0].get_text())
                    value = self._clean_text(cells[1].get_text())

                    if not label or not value:
                        continue

                    # Normalize label for matching
                    label_lower = label.lower().rstrip(':').strip()

                    # Map common labels to standardized keys
                    charge_mapping = {
                        'set-up charge': 'setup',
                        'setup charge': 'setup',
                        'set up charge': 'setup',
                        'multi-location imprint': 'multi_location_imprint',
                        'ink color match': 'ink_color_match',
                        'multi-color imprint': 'multi_color_imprint',
                        'multi color imprint': 'multi_color_imprint',
                        'change of ink': 'change_of_ink',
                        'change of copy': 'change_of_copy',
                        'additional artwork': 'additional_artwork',
                        'proof': 'proof',
                        'less than minimum': 'less_than_minimum',
                        'rush service': 'rush_service',
                        'personalization': 'personalization',
                        'die charge': 'die_charge',
                        'bpa free': 'bpa_free',
                        'qr codes': 'qr_codes',
                        'tap': 'tap',
                        'packaging options': 'packaging_options',
                        'claims statement': 'claims_statement',
                        'pricing includes': 'pricing_includes',
                        'imprint area': 'imprint_area',
                        'imprint colors': 'imprint_colors',
                        'print requirements': 'print_requirements',
                        'production time': 'production_time',
                        'fob': 'fob',
                        'shipping details': 'shipping_details',
                        'packaging': 'packaging',
                        'item size': 'item_size',
                        'colors': 'colors',
                    }

                    # Find matching key
                    matched_key = None
                    for key, mapped in charge_mapping.items():
                        if key in label_lower or label_lower in key:
                            matched_key = mapped
                            break

                    if matched_key:
                        # Extract price if present
                        price = self._extract_price(value)
                        charges[matched_key] = {
                            'text': value,
                            'price': price
                        }

        return charges

    def get_extra_charges(self, soup: BeautifulSoup) -> Dict[str, Dict[str, str]]:
        """Extract extra charges from the Extra Charges tab."""
        extra_charges = {}

        # Find the Extra Charges tab content
        extra_tab = soup.find('div', id='extra-charges')
        if extra_tab:
            tables = extra_tab.find_all('table', class_='table')
            for table in tables:
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        label = self._clean_text(cells[0].get_text())
                        value = self._clean_text(cells[1].get_text())

                        if not label or not value:
                            continue

                        label_lower = label.lower().rstrip(':').strip()

                        # Map labels
                        charge_mapping = {
                            'set-up charge': 'setup',
                            'setup charge': 'setup',
                            'multi-location imprint': 'multi_location_imprint',
                            'ink color match': 'ink_color_match',
                            'multi-color imprint': 'multi_color_imprint',
                            'change of ink': 'change_of_ink',
                            'change of copy': 'change_of_copy',
                            'additional artwork': 'additional_artwork',
                            'proof': 'proof',
                            'less than minimum': 'less_than_minimum',
                            'rush service': 'rush_service',
                            'personalization': 'personalization',
                            'die charge': 'die_charge',
                            'bpa free': 'bpa_free',
                            'qr codes': 'qr_codes',
                            'tap': 'tap',
                        }

                        matched_key = None
                        for key, mapped in charge_mapping.items():
                            if key in label_lower:
                                matched_key = mapped
                                break

                        if matched_key:
                            price = self._extract_price(value)
                            extra_charges[matched_key] = {
                                'text': value,
                                'price': price
                            }

        return extra_charges

    def get_imprint_details(self, soup: BeautifulSoup) -> Dict[str, str]:
        """Extract imprint details from the Imprint Details tab."""
        imprint_details = {}

        # Find the Imprint Details tab content
        imprint_tab = soup.find('div', id='product-detail')
        if imprint_tab:
            tables = imprint_tab.find_all('table', class_='table')
            for table in tables:
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        label = self._clean_text(cells[0].get_text())
                        value = self._clean_text(cells[1].get_text())

                        if label and value:
                            label_lower = label.lower().rstrip(':').strip()
                            imprint_details[label_lower] = value

        return imprint_details

    def get_production_shipping(self, soup: BeautifulSoup) -> Dict[str, str]:
        """Extract production and shipping details."""
        prod_shipping = {}

        prod_tab = soup.find('div', id='production-shipping')
        if prod_tab:
            tables = prod_tab.find_all('table', class_='table')
            for table in tables:
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        label = self._clean_text(cells[0].get_text())
                        value = self._clean_text(cells[1].get_text())

                        if label and value:
                            label_lower = label.lower().rstrip(':').strip()
                            prod_shipping[label_lower] = value

        return prod_shipping

    def get_product_details(self, soup: BeautifulSoup) -> Dict[str, str]:
        """Extract product details from the Product Details tab."""
        details = {}

        details_tab = soup.find('div', id='product_productdetails')
        if details_tab:
            tables = details_tab.find_all('table', class_='table')
            for table in tables:
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        label = self._clean_text(cells[0].get_text())
                        value = self._clean_text(cells[1].get_text())

                        if label and value:
                            label_lower = label.lower().rstrip(':').strip()
                            details[label_lower] = value

        return details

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

            # Wait for key elements to load
            try:
                self.wait.until(
                    EC.presence_of_element_located((By.CLASS_NAME, 'product-title'))
                )
            except TimeoutException:
                logger.warning(f"  Product title not found: {url}")

            time.sleep(1)  # Small delay for dynamic content

            soup = BeautifulSoup(self.driver.page_source, "html.parser")

            # Extract product info
            product_info = self.get_product_info(soup)
            sku = product_info.get('sku', '')
            title = product_info.get('title', '')

            if debug:
                logger.info(f"  Title: {title}, SKU: {sku}")

            # Extract colors
            colors = self.get_colors(soup)

            # Extract imprint options / decoration methods
            imprint_options = self.get_imprint_options(soup)

            # Extract all charges
            charges = self.parse_charges_table(soup)
            extra_charges = self.get_extra_charges(soup)
            imprint_details = self.get_imprint_details(soup)
            prod_shipping = self.get_production_shipping(soup)
            product_details = self.get_product_details(soup)

            # Merge all charges (extra_charges takes precedence)
            all_charges = {**charges, **extra_charges}

            # Build result rows - one per decoration method
            results = []

            # Get all unique decoration methods
            decoration_methods = imprint_options if imprint_options else ['1 Color']

            for method in decoration_methods:
                row = {
                    'base_url': url,
                    'title': title,
                    'sku': sku,
                    'color_name': colors,
                    'decoration_method': method,
                    # Setup charges
                    'setup': all_charges.get('setup', {}).get('text', ''),
                    'setup_price': all_charges.get('setup', {}).get('price', ''),
                    # Ink color match
                    'ink_color_match': all_charges.get('ink_color_match', {}).get('text', ''),
                    'ink_color_match_price': all_charges.get('ink_color_match', {}).get('price', ''),
                    # Change of ink
                    'change_of_ink': all_charges.get('change_of_ink', {}).get('text', ''),
                    'change_of_ink_price': all_charges.get('change_of_ink', {}).get('price', ''),
                    # Change of copy
                    'change_of_copy': all_charges.get('change_of_copy', {}).get('text', ''),
                    'change_of_copy_price': all_charges.get('change_of_copy', {}).get('price', ''),
                    # Multi-location imprint
                    'multi_location_imprint': all_charges.get('multi_location_imprint', {}).get('text', ''),
                    'multi_location_imprint_price': all_charges.get('multi_location_imprint', {}).get('price', ''),
                    # Multi-color imprint
                    'multi_color_imprint': all_charges.get('multi_color_imprint', {}).get('text', ''),
                    'multi_color_imprint_price': all_charges.get('multi_color_imprint', {}).get('price', ''),
                    # Additional artwork
                    'additional_artwork': all_charges.get('additional_artwork', {}).get('text', ''),
                    'additional_artwork_price': all_charges.get('additional_artwork', {}).get('price', ''),
                    # Proof
                    'proof': all_charges.get('proof', {}).get('text', ''),
                    'proof_price': all_charges.get('proof', {}).get('price', ''),
                    # Less than minimum
                    'less_than_minimum': all_charges.get('less_than_minimum', {}).get('text', ''),
                    'less_than_minimum_price': all_charges.get('less_than_minimum', {}).get('price', ''),
                    # Rush service
                    'rush_service': all_charges.get('rush_service', {}).get('text', ''),
                    'rush_service_price': all_charges.get('rush_service', {}).get('price', ''),
                    # Personalization
                    'personalization': all_charges.get('personalization', {}).get('text', ''),
                    'personalization_price': all_charges.get('personalization', {}).get('price', ''),
                    # Die charge
                    'die_charge': all_charges.get('die_charge', {}).get('text', ''),
                    'die_charge_price': all_charges.get('die_charge', {}).get('price', ''),
                    # BPA Free
                    'bpa_free': all_charges.get('bpa_free', {}).get('text', ''),
                    'bpa_free_price': all_charges.get('bpa_free', {}).get('price', ''),
                    # QR Codes
                    'qr_codes': all_charges.get('qr_codes', {}).get('text', ''),
                    'qr_codes_price': all_charges.get('qr_codes', {}).get('price', ''),
                    # TAP
                    'tap': all_charges.get('tap', {}).get('text', ''),
                    'tap_price': all_charges.get('tap', {}).get('price', ''),
                    # Imprint details
                    'imprint_area': imprint_details.get('imprint area', ''),
                    'imprint_colors': imprint_details.get('imprint colors', ''),
                    'print_requirements': imprint_details.get('print requirements', ''),
                    # Production & Shipping
                    'production_time': prod_shipping.get('production time', ''),
                    'fob': prod_shipping.get('fob', ''),
                    'shipping_details': prod_shipping.get('shipping details', ''),
                    'packaging': prod_shipping.get('packaging', ''),
                    # Product details
                    'pricing_includes': product_details.get('pricing includes', ''),
                    'item_size': product_details.get('item size', ''),
                    # Comment - combined notes
                    'comment': self._build_comment(all_charges, imprint_details, prod_shipping)
                }

                results.append(row)

            if results:
                self.stats['found'] += len(results)
                if debug:
                    logger.info(f"  ✓ Found {len(results)} decoration method rows")
            else:
                self.stats['not_found'] += 1
                if debug:
                    logger.info(f"  ✗ No decoration data found")

            return results

        except Exception as e:
            logger.error(f"  Error processing {url}: {e}")
            self.stats['errors'] += 1
            return []

    def _build_comment(self, charges: Dict, imprint_details: Dict, prod_shipping: Dict) -> str:
        """Build a comment string with additional relevant information."""
        comments = []

        # Add pricing includes
        if charges.get('pricing_includes', {}).get('text'):
            comments.append(f"Pricing Includes: {charges['pricing_includes']['text']}")

        # Add imprint area
        if imprint_details.get('imprint area'):
            comments.append(f"Imprint Area: {imprint_details['imprint area']}")

        # Add personalization note
        if charges.get('personalization', {}).get('text'):
            comments.append(f"Personalization: {charges['personalization']['text']}")

        return ' | '.join(comments) if comments else ''

    def run(self, urls: List[str], debug: bool = False) -> List[Dict]:
        """Run the scraper for a list of URLs."""
        start_time = time.time()

        try:
            self.setup_driver()

            all_rows = []

            for i, url in enumerate(urls, 1):
                logger.info(f"Processing {i}/{len(urls)}: {url}")
                rows = self.process_product(url, debug)
                all_rows.extend(rows)
                time.sleep(2)  # Delay between requests

            # Save results
            self._save_results(all_rows)

            # Log summary
            elapsed = time.time() - start_time
            self._log_summary(elapsed)

            return all_rows

        except Exception as e:
            logger.error(f"Scraper error: {e}")
            raise
        finally:
            self.cleanup()

    def _format_row(self, data: Dict) -> List[str]:
        """Format a single row for CSV output."""
        return [
            data.get('base_url', ''),
            data.get('title', ''),
            data.get('sku', ''),
            data.get('color_name', ''),
            data.get('decoration_method', ''),
            data.get('setup', ''),
            data.get('setup_price', ''),
            data.get('ink_color_match', ''),
            data.get('ink_color_match_price', ''),
            data.get('change_of_ink', ''),
            data.get('change_of_ink_price', ''),
            data.get('change_of_copy', ''),
            data.get('change_of_copy_price', ''),
            data.get('multi_location_imprint', ''),
            data.get('multi_location_imprint_price', ''),
            data.get('multi_color_imprint', ''),
            data.get('multi_color_imprint_price', ''),
            data.get('additional_artwork', ''),
            data.get('additional_artwork_price', ''),
            data.get('proof', ''),
            data.get('proof_price', ''),
            data.get('less_than_minimum', ''),
            data.get('less_than_minimum_price', ''),
            data.get('rush_service', ''),
            data.get('rush_service_price', ''),
            data.get('personalization', ''),
            data.get('personalization_price', ''),
            data.get('die_charge', ''),
            data.get('die_charge_price', ''),
            data.get('bpa_free', ''),
            data.get('bpa_free_price', ''),
            data.get('qr_codes', ''),
            data.get('qr_codes_price', ''),
            data.get('tap', ''),
            data.get('tap_price', ''),
            data.get('imprint_area', ''),
            data.get('imprint_colors', ''),
            data.get('print_requirements', ''),
            data.get('production_time', ''),
            data.get('fob', ''),
            data.get('shipping_details', ''),
            data.get('packaging', ''),
            data.get('pricing_includes', ''),
            data.get('item_size', ''),
            data.get('comment', '')
        ]

    def _save_results(self, rows: List[Dict], filename: str = 'aakron_decoration_data.csv') -> None:
        """Save results to CSV."""
        if not rows:
            logger.warning("No data to save")
            return

        headers = [
            'base_url', 'title', 'sku', 'color_name', 'decoration_method',
            'setup', 'setup_price',
            'ink_color_match', 'ink_color_match_price',
            'change_of_ink', 'change_of_ink_price',
            'change_of_copy', 'change_of_copy_price',
            'multi_location_imprint', 'multi_location_imprint_price',
            'multi_color_imprint', 'multi_color_imprint_price',
            'additional_artwork', 'additional_artwork_price',
            'proof', 'proof_price',
            'less_than_minimum', 'less_than_minimum_price',
            'rush_service', 'rush_service_price',
            'personalization', 'personalization_price',
            'die_charge', 'die_charge_price',
            'bpa_free', 'bpa_free_price',
            'qr_codes', 'qr_codes_price',
            'tap', 'tap_price',
            'imprint_area', 'imprint_colors', 'print_requirements',
            'production_time', 'fob', 'shipping_details', 'packaging',
            'pricing_includes', 'item_size', 'comment'
        ]

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                for data in rows:
                    writer.writerow(self._format_row(data))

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

    # OPTIONAL: Set this to a valid chromedriver.exe path if you want to use one.
    # Set to None to let Selenium auto-download the correct driver (recommended).
    DRIVER_PATH = None
    # Example: DRIVER_PATH = r"C:\WebDriver\bin\chromedriver.exe"

    # (your URLS list here, unchanged)
    URLS = [
            "https://www.aakronline.com/en_us/product/mood-erasers-1",
            "https://www.aakronline.com/en_us/product/rpet-fold-away-sling-bag-1",
            "https://www.aakronline.com/en_us/product/rpet-striped-tote-bag-2",
            "https://www.aakronline.com/en_us/product/rpet-fold-away-carry-all",
            "https://www.aakronline.com/en_us/product/recycled-promo-pot",
            "https://www.aakronline.com/en_us/product/rpet-drawstring-backpack",
            "https://www.aakronline.com/en_us/product/recycled-pet-16-oz-pint-glass",
            "https://www.aakronline.com/en_us/product/recycled-pet-12-oz-stemless-wine-glass",
            "https://www.aakronline.com/en_us/product/recycled-pet-24-oz-bottle-with-push-n-pull-cap",
            "https://www.aakronline.com/en_us/product/recycled-pet-24-oz-bottle-with-flip-top-cap",
            "https://www.aakronline.com/en_us/product/halcyon-r-17-oz-deluxe-bottle",
            "https://www.aakronline.com/en_us/product/halcyon-r-25-oz-stainless-quest-bottle",
            "https://www.aakronline.com/en_us/product/exercise-stretch-band",
            "https://www.aakronline.com/en_us/product/recycled-privacy-cover",
            "https://www.aakronline.com/en_us/product/hip-r-reusable-utensils",
            "https://www.aakronline.com/en_us/product/hip-r-22-oz-suga-bottle",
            "https://www.aakronline.com/en_us/product/hip-r-19-oz-live-eco-bottle",
            "https://www.aakronline.com/en_us/product/hip-r-16-oz-moka-cup",
            "https://www.aakronline.com/en_us/product/enviro-cellulose-sponge-full-color-digital",
            "https://www.aakronline.com/en_us/product/mood-12-oz-stadium-cup",
            "https://www.aakronline.com/en_us/product/mood-17-oz-confetti-stadium-cup",
            "https://www.aakronline.com/en_us/product/mood-17-oz-stadium-cup",
            "https://www.aakronline.com/en_us/product/circular-16-oz-cup-1",
            "https://www.aakronline.com/en_us/product/circular-12-oz-now-cup",
            "https://www.aakronline.com/en_us/product/circular-16-oz-recycled-stainless-cup",
            "https://www.aakronline.com/en_us/product/circular-25-oz-recycled-stainless-bottle",
            "https://www.aakronline.com/en_us/product/circular-12-oz-cup",
            "https://www.aakronline.com/en_us/product/takeya-r-18-oz-actives-with-spout-lid",
            "https://www.aakronline.com/en_us/product/takeya-r-2-qt-cold-brew-coffee-maker",
            "https://www.aakronline.com/en_us/product/takeya-r-1-qt-cold-brew-coffee-maker",
            "https://www.aakronline.com/en_us/product/6-microhalt-ruler",
        ]

    scraper = AAKronDecorationScraper(
        driver_path=DRIVER_PATH,   # None -> auto-manage
        headless=True,
        timeout=20
    )

    try:
        results = scraper.run(URLS, debug=True)
        # ... rest unchanged
    except Exception as e:
        logger.error(f"Main execution error: {e}")
        if scraper:
            scraper.cleanup()
        raise



if __name__ == "__main__":
    main()