import csv
import logging
import re
import time
from typing import Dict, List, Optional
from urllib.parse import urljoin, quote

from bs4 import BeautifulSoup
from seleniumbase import SB

# -----------------------------------------------------------------------------
# Logging configuration
# -----------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("gill_line_scraper.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


class GillLineScraper:
    """Scraper for gill-line.com product data."""

    BASE_URL = "https://www.gill-line.com"
    SEARCH_URL = f"{BASE_URL}/product/search/{{sku}}?ScrollPosition=0&PageView=grid"

    def __init__(self, headless: bool = True, timeout: int = 30):
        self.headless = headless
        self.timeout = timeout
        self.stats = {"total": 0, "found": 0, "not_found": 0, "errors": 0}
        self.sb = None

    # -------------------------------------------------------------------------
    # Main entry point
    # -------------------------------------------------------------------------
    def run(self, skus: List[str], debug: bool = False) -> List[Dict]:
        start = time.time()
        all_rows: List[Dict] = []

        with SB(
            uc=True,
            incognito=True,
            test=False,
            headless=self.headless,
            maximize=True,
            locale_code="en",
        ) as sb:
            self.sb = sb

            # Warm-up
            logger.info("Warming up session...")
            try:
                self.sb.driver.uc_open_with_reconnect(self.BASE_URL, 3)
                time.sleep(2)
            except Exception as e:
                logger.warning(f"Warm-up error: {e}")

            for i, sku in enumerate(skus, 1):
                logger.info(f"\n[{i}/{len(skus)}] Processing SKU: {sku}")
                try:
                    rows = self.process_sku(sku, debug)
                    all_rows.extend(rows)
                except Exception as e:
                    logger.error(f"  ✗ Unexpected error for {sku}: {e}")
                    self.stats["errors"] += 1
                time.sleep(1)

            elapsed = time.time() - start
            self._log_summary(elapsed)

        return all_rows

    # -------------------------------------------------------------------------
    # Helpers for waiting
    # -------------------------------------------------------------------------
    def _wait_for_search_results(self, timeout: int = None) -> bool:
        """Wait for product cards or a 'no results' message."""
        timeout = timeout or self.timeout
        start = time.time()
        while time.time() - start < timeout:
            try:
                html = self.sb.get_page_source()
                if 'class="card product-card"' in html or "no products found" in html.lower():
                    return True
            except Exception:
                pass
            time.sleep(0.3)
        return False

    def _wait_for_product_page(self, timeout: int = None) -> bool:
        """Wait for the pricing table and color swatches to load."""
        timeout = timeout or self.timeout
        start = time.time()
        while time.time() - start < timeout:
            try:
                html = self.sb.get_page_source()
                # The pricing table and the color container are key indicators
                if 'id="detailPriceTable"' in html and 'class="colorVariantContainer"' in html:
                    return True
            except Exception:
                pass
            time.sleep(0.3)
        return False

    # -------------------------------------------------------------------------
    # Search result parsing
    # -------------------------------------------------------------------------
    def find_product_url(self, base_sku: str, debug: bool = False) -> Optional[str]:
        """Search for a SKU and return the most likely product URL."""
        search_url = self.SEARCH_URL.format(sku=quote(base_sku))
        if debug:
            logger.info(f"  Searching: {search_url}")

        try:
            self.sb.driver.uc_open_with_reconnect(search_url, 2)
            if not self._wait_for_search_results():
                logger.warning(f"  Search results did not load for {base_sku}")
                return None

            soup = BeautifulSoup(self.sb.get_page_source(), "html.parser")
            if "no products found" in soup.get_text().lower():
                if debug:
                    logger.info(f"  No results for SKU: {base_sku}")
                return None

            # Find the first product card
            card = soup.find("div", class_="card product-card")
            if not card:
                logger.warning(f"  No product card found for {base_sku}")
                return None

            # Extract URL from the product name link
            name_link = card.select_one("h4.product-name a[href]")
            if name_link:
                href = name_link.get("href", "")
                if "/product/" in href:
                    url = urljoin(self.BASE_URL, href)
                    if debug:
                        logger.info(f"  Found URL: {url}")
                    return url

            # Fallback: any product link inside the card
            for a in card.find_all("a", href=True):
                href = a.get("href", "")
                if "/product/" in href and "/search/" not in href:
                    url = urljoin(self.BASE_URL, href)
                    if debug:
                        logger.info(f"  Found URL (fallback): {url}")
                    return url

            return None
        except Exception as e:
            logger.error(f"  Error searching for {base_sku}: {e}")
            return None

    # -------------------------------------------------------------------------
    # Product page parsing
    # -------------------------------------------------------------------------
    def _extract_sku(self, soup: BeautifulSoup, base_sku: str) -> str:
        """Extract the SKU from the product page."""
        # Primary: hidden input or h5 with aria-label
        h5 = soup.find("h5", attrs={"aria-label": "Productcode"})
        if h5:
            text = h5.get_text(strip=True)
            # Remove the '#' prefix
            return text.lstrip("#").strip()
        # Fallback: hidden input
        inp = soup.find("input", id="hdnDetailPageProductCode")
        if inp and inp.get("value"):
            return inp["value"]
        return base_sku

    def _extract_description(self, soup: BeautifulSoup) -> str:
        """Extract the product description (title)."""
        # Primary: h1 with class page-heading
        h1 = soup.find("h1", class_="page-heading")
        if h1:
            span = h1.find("span")
            if span:
                return span.get_text(strip=True)
            return h1.get_text(strip=True)
        # Fallback: meta og:title or title tag
        og = soup.find("meta", property="og:title")
        if og:
            return og.get("content", "").strip()
        title = soup.find("title")
        if title:
            return title.get_text(strip=True)
        return ""

    def _extract_image_url(self, soup: BeautifulSoup) -> str:
        """Extract the main product image URL."""
        img = soup.find("img", id="ProdDefaultImg")
        if img:
            # data-origin is usually the large/medium version
            url = img.get("data-origin") or img.get("src")
            if url:
                # Ensure absolute URL
                if not url.startswith("http"):
                    url = urljoin(self.BASE_URL, url)
                return url
        # Fallback: og:image
        og = soup.find("meta", property="og:image")
        if og:
            return og.get("content", "").strip()
        return ""

    def _extract_colors(self, soup: BeautifulSoup) -> List[str]:
        """Extract color/layout names from the variant swatches."""
        colors = []
        seen = set()

        # The swatches are inside div.colorVariantContainer
        container = soup.find("div", class_="colorVariantContainer")
        if not container:
            return ["N/A"]

        # Each swatch is a div with class "variant-image"
        for item in container.find_all("div", class_="variant-image"):
            # The text inside the span.colorname is the layout/color name
            name_span = item.find("span", class_="colorname")
            if name_span:
                name = name_span.get_text(strip=True)
                if name and name not in seen:
                    seen.add(name)
                    colors.append(name)

        return colors or ["N/A"]

    def _extract_prices_and_quantities(
        self, soup: BeautifulSoup
    ) -> (List[str], List[str], str):
        """Extract price tiers and quantities from the pricing table."""
        prices = []
        quantities = []
        comment = ""

        table = soup.find("table", id="detailPriceTable")
        if not table:
            return [], [], "No pricing table found"

        # --- Quantities ---
        # They are in the first row, inside td with class like "quantity_1"
        header_row = table.find("tr")
        if header_row:
            for td in header_row.find_all("td", class_=re.compile(r"quantity_\d+")):
                text = td.get_text(strip=True)
                if text:
                    # Remove commas and non-numeric characters
                    qty = re.sub(r"[^\d]", "", text)
                    if qty:
                        quantities.append(qty)

        # --- Prices ---
        # Prices are in subsequent rows, inside td with class like "Price _1"
        # The first price row is the one we want (usually "Full Color")
        price_row = table.find("tr", class_=None)  # The first data row after header
        # Find the first row that contains price cells
        for row in table.find_all("tr")[1:]:
            price_cells = row.find_all("td", class_=re.compile(r"Price _\d+"))
            if price_cells:
                for cell in price_cells:
                    span = cell.find("span", class_="Productprice")
                    if span:
                        price_text = span.get_text(strip=True).replace(",", "")
                        try:
                            # Keep as string for CSV, but validate it's numeric
                            float(price_text)
                            prices.append(price_text)
                        except ValueError:
                            pass
                if prices:
                    break  # Only take the first price row

        # --- Discount code ---
        disc_cell = table.find("td", class_="td_discode")
        if disc_cell:
            disc = disc_cell.get_text(strip=True)
            if disc:
                comment = f"Discount code: {disc}"

        # --- Comment on mismatches ---
        if prices and quantities and len(prices) != len(quantities):
            mismatch = f"Price/qty mismatch: {len(prices)}P/{len(quantities)}Q"
            comment = f"{comment}; {mismatch}" if comment else mismatch
        if not prices:
            comment = f"{comment}; No prices" if comment else "No prices"
        if not quantities:
            comment = f"{comment}; No quantities" if comment else "No quantities"

        return prices, quantities, comment

    def parse_product_page(
        self, url: str, base_sku: str, debug: bool = False
    ) -> Optional[Dict]:
        """Parse a product page and return a dictionary of data."""
        if debug:
            logger.info(f"  Parsing: {url}")

        try:
            self.sb.driver.uc_open_with_reconnect(url, 2)
            if not self._wait_for_product_page():
                logger.warning(f"  Product page did not load fully: {url}")
                # Continue anyway; we might get partial data

            soup = BeautifulSoup(self.sb.get_page_source(), "html.parser")

            sku = self._extract_sku(soup, base_sku)
            description = self._extract_description(soup)
            image_url = self._extract_image_url(soup)
            colors = self._extract_colors(soup)
            prices, quantities, comment = self._extract_prices_and_quantities(soup)

            return {
                "base_sku": base_sku,
                "sku": sku,
                "description": description,
                "url": url,
                "image_url": image_url,
                "colors": colors,
                "prices": prices,
                "quantities": quantities,
                "comment": comment,
            }
        except Exception as e:
            logger.error(f"  Error parsing {url}: {e}")
            return None

    # -------------------------------------------------------------------------
    # Process a single SKU
    # -------------------------------------------------------------------------
    def process_sku(self, base_sku: str, debug: bool = False) -> List[Dict]:
        """Process a single SKU and return a list of row dictionaries."""
        self.stats["total"] += 1
        if debug:
            logger.info(f"Processing: {base_sku}")

        url = self.find_product_url(base_sku, debug)
        if not url:
            self.stats["not_found"] += 1
            return []

        data = self.parse_product_page(url, base_sku, debug)
        if not data:
            self.stats["errors"] += 1
            return []

        rows = []
        # Create a row for each color/layout
        colors = data["colors"]
        if not colors:
            colors = ["N/A"]

        for color in colors:
            rows.append(
                {
                    "base_sku": data["base_sku"],
                    "sku": data["sku"],
                    "color_name": color,
                    "price": data["prices"],
                    "quantities": data["quantities"],
                    "description": data["description"],
                    "url": data["url"],
                    "image_url": data["image_url"],
                    "comment": data["comment"],
                }
            )

        self.stats["found"] += len(rows)
        if debug:
            logger.info(
                f"  ✓ {len(rows)} row(s) | Prices: {data['prices']} | Qtys: {data['quantities']}"
            )
            for row in rows:
                logger.info(f"    {row['color_name']} -> {row['image_url']}")

        return rows

    # -------------------------------------------------------------------------
    # Output
    # -------------------------------------------------------------------------
    def save_csv(self, rows: List[Dict], filename: str = "gill_line_output.csv"):
        """Save the extracted data to a CSV file."""
        if not rows:
            logger.warning("No data to save.")
            return

        headers = [
            "BaseSKU",
            "SKU",
            "Color",
            "Description",
            "URL",
            "ImageURL",
            "Comment",
            "P1",
            "Q1",
            "P2",
            "Q2",
            "P3",
            "Q3",
            "P4",
            "Q4",
            "P5",
            "Q5",
            "P6",
            "Q6",
            "P7",
            "Q7",
        ]

        with open(filename, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for row in rows:
                writer.writerow(self._format_row(row))

        logger.info(f"Saved {len(rows)} rows to {filename}")

    def _format_row(self, data: Dict) -> List[str]:
        """Format a data row for CSV output."""
        prices = list(data.get("price", []))
        quantities = list(data.get("quantities", []))

        # Pad lists to 7 entries
        while len(prices) < 7:
            prices.append("")
        while len(quantities) < 7:
            quantities.append("")

        row = [
            data.get("base_sku", ""),
            data.get("sku", ""),
            data.get("color_name", ""),
            data.get("description", ""),
            data.get("url", ""),
            data.get("image_url", ""),
            data.get("comment", ""),
        ]

        for i in range(7):
            row.append(prices[i])
            row.append(quantities[i])

        return row

    def _log_summary(self, elapsed: float):
        """Log a summary of the scraping session."""
        logger.info("=" * 60)
        logger.info("SCRAPER SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Total SKUs processed: {self.stats['total']}")
        logger.info(f"✅ Found rows: {self.stats['found']}")
        logger.info(f"❌ Not found: {self.stats['not_found']}")
        logger.info(f"⚠️  Errors: {self.stats['errors']}")
        logger.info(f"⏱️  Total time: {elapsed:.2f}s")
        if self.stats["total"]:
            logger.info(f"📊 Average time per SKU: {elapsed / self.stats['total']:.2f}s")
        logger.info("=" * 60)


# -----------------------------------------------------------------------------
# Main execution
# -----------------------------------------------------------------------------
def main():
    # List of SKUs to scrape
    SKUS = [
        "181801",
        "180001",
        "7611",
        "180411"
    ]

    # Filter out obvious placeholders for the demo

    scraper = GillLineScraper(headless=True, timeout=30)

    try:
        results = scraper.run(SKUS, debug=True)
        scraper.save_csv(results, "gill_line_output.csv")

        print("\n" + "=" * 80)
        print(f"Total rows extracted: {len(results)}")
        for i, r in enumerate(results[:10], 1):
            print(
                f"  {i}. SKU: {r['sku']} | Color: {r['color_name']} | "
                f"Image: {r['image_url'][:70]}..."
            )
        if len(results) > 10:
            print(f"  ... and {len(results) - 10} more.")
        print("📊 Results saved to gill_line_output.csv")
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()