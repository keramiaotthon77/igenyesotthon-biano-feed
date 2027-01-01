"""Read-only Shopify -> Heureka-style Biano XML (Python standard library only)."""
import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
QUERY = """
query BianoVariants($after: String) {
  productVariants(first: 50, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id title price barcode inventoryQuantity availableForSale
      image { url }
      selectedOptions { name value }
      product {
        id title handle status onlineStoreUrl description vendor productType tags
        hasOnlyDefaultVariant isGiftCard featuredImage { url }
      }
    }
  }
}
"""

PRODUCT_QUERY = """
query BianoProducts($after: String) {
  products(first: 10, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id title handle status onlineStoreUrl description vendor productType tags
      hasOnlyDefaultVariant isGiftCard featuredImage { url }
      variants(first: 20) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id title price barcode inventoryQuantity availableForSale
          image { url }
          selectedOptions { name value }
        }
      }
    }
  }
}
"""
PRODUCT_VARIANTS_QUERY = """
query BianoProductVariants($id: ID!, $after: String) {
  product(id: $id) {
    variants(first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id title price barcode inventoryQuantity availableForSale
        image { url }
        selectedOptions { name value }
      }
    }
  }
}
"""

def normalize(value):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", str(value or "").casefold())
                    if not unicodedata.combining(c)).split())

def safe(value):
    return "".join(c for c in str(value or "") if c in "\t\n\r" or
                   0x20 <= ord(c) <= 0xD7FF or 0xE000 <= ord(c) <= 0xFFFD or
                   0x10000 <= ord(c) <= 0x10FFFF).strip()

def request_json(url, payload, headers=None, form=False):
    data = urllib.parse.urlencode(payload).encode() if form else json.dumps(payload).encode()
    headers = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json",
               "Accept": "application/json", **(headers or {})}
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise RuntimeError(f"Shopify HTTP {error.code}; ellenorizd a jogosultsagokat.") from None
            try:
                delay = min(60, float(error.headers.get("Retry-After", 2 ** attempt)))
            except ValueError:
                delay = 2 ** attempt
        except (urllib.error.URLError, TimeoutError):
            if attempt == 5:
                raise RuntimeError("Shopify halozati hiba.") from None
            delay = 2 ** attempt
        time.sleep(delay)
    raise RuntimeError("Shopify retry limit")

class Shopify:
    def __init__(self, config):
        shop = os.environ.get("SHOPIFY_SHOP", "").strip().lower().removeprefix("https://").rstrip("/")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", shop):
            raise RuntimeError("SHOPIFY_SHOP: a bolt .myshopify.com cime szukseges.")
        self.base = f"https://{shop}"
        token = os.environ.get("SHOPIFY_ACCESS_TOKEN", "").strip()
        if not token:
            cid = os.environ.get("SHOPIFY_CLIENT_ID", "")
            secret = os.environ.get("SHOPIFY_CLIENT_SECRET", "")
            if not cid or not secret:
                raise RuntimeError("Hianyzik a Shopify Client ID / Client Secret.")
            result = request_json(self.base + "/admin/oauth/access_token",
                {"grant_type": "client_credentials", "client_id": cid, "client_secret": secret}, form=True)
            token = result.get("access_token")
            if not token:
                raise RuntimeError("Shopify nem adott access tokent.")
        self.headers = {"X-Shopify-Access-Token": token}
        self.endpoint = self.base + "/admin/api/" + config["api_version"] + "/graphql.json"
    def query(self, query, variables=None):
        for attempt in range(6):
            result = request_json(self.endpoint, {"query": query, "variables": variables or {}}, self.headers)
            errors = result.get("errors", [])
            if not errors:
                return result["data"]
            if all(e.get("extensions", {}).get("code") == "THROTTLED" for e in errors) and attempt < 5:
                time.sleep(2 ** attempt)
                continue
            # Only error codes, never credentials or raw response.
            codes = ", ".join(str(e.get("extensions", {}).get("code", "GRAPHQL_ERROR")) for e in errors)
            raise RuntimeError("Shopify GraphQL hiba: " + codes)
        raise RuntimeError("Shopify rate limit")
    def variants(self, config):
        shop = self.query("query { shop { currencyCode taxesIncluded primaryDomain { host } } }")["shop"]
        if shop["primaryDomain"]["host"].lower().removeprefix("www.") != config["shop_domain"]:
            raise RuntimeError("Nem az Igényes Otthon boltjához kapcsolódtunk.")
        if shop["currencyCode"] != "HUF" or not shop["taxesIncluded"]:
            raise RuntimeError("A feed HUF és bruttó árakat igényel; ellenőrizd a Shopify beállításokat.")
        print("Shopify kapcsolat: ellenőrizve (Igényes Otthon, HUF, bruttó ár).")
        count = 0
        for page in self.pages(lambda cursor: self.query(QUERY, {"after": cursor})["productVariants"]):
            count += len(page["nodes"])
            yield from page["nodes"]
        if count:
            print(f"Shopify közvetlen variánslekérdezés: {count} elem.")
            return
        print("Közvetlen variánslekérdezés üres; tartalék terméklekérdezés indul.")
        product_count = 0
        for page in self.pages(lambda cursor: self.query(PRODUCT_QUERY, {"after": cursor})["products"]):
            for product in page["nodes"]:
                product_count += 1
                product = dict(product)
                initial = product.pop("variants")
                def subsequent(cursor):
                    result = self.query(PRODUCT_VARIANTS_QUERY, {"id": product["id"], "after": cursor})
                    if not result.get("product"):
                        raise RuntimeError("A termék a lapozás közben eltűnt; új futtatás szükséges.")
                    return result["product"]["variants"]
                for variant_page in self.pages(subsequent, initial):
                    for variant in variant_page["nodes"]:
                        count += 1
                        yield {**variant, "product": product}
        print(f"Shopify tartalék lekérdezés: {product_count} termék, {count} változat.")

    @staticmethod
    def pages(fetch, initial=None):
        page = initial if initial is not None else fetch(None)
        seen = set()
        while True:
            yield page
            if not page["pageInfo"]["hasNextPage"]:
                break
            cursor = page["pageInfo"]["endCursor"]
            if not cursor or cursor in seen:
                raise RuntimeError("Hibas Shopify lapozas; a feed nem kerul ki.")
            seen.add(cursor)
            page = fetch(cursor)


def numeric_id(gid):
    value = str(gid).rsplit("/", 1)[-1]
    if not value.isdigit():
        raise ValueError("Érvénytelen Shopify ID")
    return value

def valid_ean(barcode):
    v = str(barcode or "").strip()
    if not v.isascii() or not v.isdigit() or len(v) not in (8, 13):
        return ""
    return v if (sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(reversed(v))) % 10 == 0) else ""

def preferred_group(vendor, cfg):
    # Explicit brand aliases, allowing suffixes such as the supplier's country.
    vendor = normalize(vendor)
    for group, rule in cfg.get("preferred_vendor_groups", {}).items():
        for alias in rule["aliases"]:
            alias = normalize(alias)
            if vendor == alias or vendor.startswith(alias + " "):
                return group
    return None

def candidate(v, cfg):
    p = v["product"]
    if p["status"] != "ACTIVE" or not p.get("onlineStoreUrl") or p.get("isGiftCard"):
        return None, "nem publikus vagy ajandekkartya"
    if not v.get("availableForSale") or (v.get("inventoryQuantity") or 0) <= 0:
        return None, "nincs pozitiv keszlet"
    price = Decimal(v["price"])
    if not price.is_finite() or price <= 0 or price <= Decimal(str(cfg["minimum_price_huf"])):
        return None, "arhatar"
    tags = {normalize(t) for t in p.get("tags", [])}
    tagged = normalize(cfg["include_tag"]) in tags
    if normalize(cfg["exclude_tag"]) in tags:
        return None, "kizart tag"
    vendor = normalize(p.get("vendor"))
    group = preferred_group(vendor, cfg)
    if vendor in {normalize(x) for x in cfg["exclude_vendors"]}:
        return None, "kizart marka"
    if cfg["include_vendors"] and vendor not in {normalize(x) for x in cfg["include_vendors"]}:
        return None, "markaszures"
    product_text = normalize(" ".join([p["title"], p.get("productType") or "", " ".join(p.get("tags", []))]))
    if any(normalize(k) in product_text for k in cfg["exclude_keywords"] if k):
        return None, "kizart kifejezes"
    matching = [i for i, k in enumerate(cfg["include_keywords"]) if k and normalize(k) in product_text]
    if not tagged and (cfg["only_tagged"] or (cfg["include_keywords"] and not matching and not group)):
        return None, "kategoriakivul"
    picture = (v.get("image") or p.get("featuredImage") or {}).get("url")
    if not picture or urllib.parse.urlsplit(picture).scheme != "https":
        return None, "nincs kep"
    name = safe(p["title"])
    if not p.get("hasOnlyDefaultVariant") and v.get("title") and v["title"] != "Default Title":
        variant_name = safe(v["title"])
        name = f"{name[:max(1, 197-len(variant_name))]} – {variant_name}"
    if not name or not safe(p.get("description")):
        return None, "hianyzo nev vagy leiras"
    vid = numeric_id(v["id"])
    pid = numeric_id(p["id"])
    url = f'https://{cfg["shop_domain"]}/products/{urllib.parse.quote(p["handle"], safe="")}?variant={vid}'
    vendor_delivery = {normalize(k): value for k, value in cfg["vendor_delivery_days"].items()}
    delay = vendor_delivery.get(vendor, cfg["stock_delivery_days"])
    if delay is not None and (type(delay) is not int or delay < 0):
        raise ValueError("A szállítási napok csak nemnegatív egész számok lehetnek.")
    row = {
        "id": vid, "group": pid, "title": name[:200], "description": safe(p["description"]),
        "url": url, "image": picture, "price": format(price, "f"),
        "vendor": safe(p.get("vendor")), "category": safe(p.get("productType")),
        "ean": valid_ean(v.get("barcode")), "delivery": delay,
        "params": [(safe(o["name"]), safe(o["value"])) for o in v.get("selectedOptions", [])
                   if normalize(o["name"]) != "title" and o["value"] != "Default Title"],
        "preferred_group": group,
        "priority": (-int(tagged), min(matching, default=999), int(vid))
    }
    return row, None

def select(variants, cfg):
    candidates = []
    skipped = Counter()
    seen = set()
    for v in variants:
        row, reason = candidate(v, cfg)
        if row is None:
            skipped[reason] += 1
        else:
            if row["id"] in seen:
                raise ValueError("Duplikált variánsazonosító")
            seen.add(row["id"])
            candidates.append(row)
    candidates.sort(key=lambda r: r["priority"])
    limit = cfg["maximum_items"]
    if limit is None:
        return candidates, skipped, len(candidates)
    if type(limit) is not int or limit < 1:
        raise ValueError("A maximum_items pozitív egész szám vagy null lehet.")
    selected = []
    selected_ids = set()
    def add(row):
        if len(selected) < limit and row["id"] not in selected_ids:
            selected.append(row)
            selected_ids.add(row["id"])
    # User-tagged items retain priority over automatic reservations.
    for row in candidates:
        if row["priority"][0] == -1:
            add(row)
    for group, rule in cfg.get("preferred_vendor_groups", {}).items():
        reserved = rule["reserved_items"]
        if type(reserved) is not int or reserved < 0:
            raise ValueError("Érvénytelen márka-kvóta")
        already = sum(r["preferred_group"] == group for r in selected)
        for row in candidates:
            if already >= reserved or len(selected) >= limit:
                break
            if row["preferred_group"] == group and row["id"] not in selected_ids:
                add(row)
                already += 1
        print(f"Márka {group}: alkalmas {sum(r['preferred_group'] == group for r in candidates)}, kiválasztva {already}.")
    for row in candidates:
        add(row)
    return selected, skipped, len(candidates)

def xml_file(rows, path, publish=False):
    if not rows:
        raise RuntimeError("Üres feed: a meglévő XML nem lesz felülírva.")
    if publish and any(r["delivery"] is None for r in rows):
        raise RuntimeError("Hiányzó megerősített szállítási idő (config.json). Publikálás leállítva.")
    root = ET.Element("SHOP")
    for r in rows:
        item = ET.SubElement(root, "SHOPITEM")
        fields = {"ITEM_ID": r["id"], "ITEMGROUP_ID": r["group"], "PRODUCTNAME": r["title"],
                  "DESCRIPTION": r["description"], "URL": r["url"], "IMGURL": r["image"],
                  "PRICE_VAT": r["price"], "MANUFACTURER": r["vendor"],
                  "CATEGORYTEXT": r["category"], "EAN": r["ean"], "DELIVERY_DATE": r["delivery"]}
        for k, val in fields.items():
            if val is not None and val != "":
                ET.SubElement(item, k).text = str(val)
        for k, val in r["params"]:
            if k and val:
                param = ET.SubElement(item, "PARAM")
                ET.SubElement(param, "PARAM_NAME").text = k
                ET.SubElement(param, "VAL").text = val
    ET.indent(root, space="  ")
    path.parent.mkdir(parents=True, exist_ok=True)
    tree = ET.ElementTree(root)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    checked = ET.parse(path).findall("SHOPITEM")
    if len(checked) != len(rows):
        raise RuntimeError("XML ellenőrzés sikertelen")
    required = ("ITEM_ID", "PRODUCTNAME", "DESCRIPTION", "URL", "IMGURL", "PRICE_VAT")
    if any(not item.findtext(tag) for item in checked for tag in required):
        raise RuntimeError("Hiányzó kötelező XML-mező")

def report(rows, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["ITEM_ID","Termék","Bruttó ár (Ft)","Márka","Kategória","Szállítási nap","URL"])
        for r in rows:
            vals = [r["id"], r["title"], r["price"], r["vendor"], r["category"],
                    r["delivery"] if r["delivery"] is not None else "MEGERŐSÍTENDŐ", r["url"]]
            writer.writerow(["'" + str(x) if str(x).startswith(("=", "+", "-", "@")) else x for x in vals])

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    api = Shopify(cfg)
    rows, skipped, eligible = select(api.variants(cfg), cfg)
    report(rows, ROOT / "preview" / "termeklista.csv")
    print(f"Alkalmas változat: {eligible}; kiválasztva: {len(rows)}; szállítási idő hiányzik: {sum(r['delivery'] is None for r in rows)}")
    print("Kizárások:", dict(skipped))
    print("Márkák a feedben:", dict(sorted(Counter(r["vendor"] or "(nincs márka)" for r in rows).items())))
    xml_file(rows, ROOT / ("dist" if args.publish else "preview") / "biano.xml", args.publish)
    print("XML szerkezet ellenőrizve.")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Hiba: {e}", file=sys.stderr)
        sys.exit(1)
