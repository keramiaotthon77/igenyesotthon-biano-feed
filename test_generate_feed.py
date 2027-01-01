import copy
import json
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET
from generate_feed import ROOT, Shopify, candidate, select, xml_file, valid_ean

CFG = json.loads((ROOT / "config.json").read_text())
BASE = {
    "id": "gid://shopify/ProductVariant/12345", "title": "140x180 cm", "price": "12990.00",
    "barcode": "4006381333931", "inventoryQuantity": 2, "availableForSale": True,
    "image": None, "selectedOptions": [{"name": "Méret", "value": "140x180 cm"}],
    "product": {"id": "gid://shopify/Product/99", "status": "ACTIVE",
         "onlineStoreUrl": "https://igenyesotthon.hu/products/test", "description": "Árvíztűrő & tükör <teszt>",
         "title": "Gobelin asztalterítő", "handle": "test", "vendor": "Cortimex",
         "productType": "Asztalterítő", "tags": [], "isGiftCard": False, "hasOnlyDefaultVariant": False,
         "featuredImage": {"url": "https://cdn.shopify.com/test.jpg"}}
}

class Tests(unittest.TestCase):
    def test_empty_variant_query_falls_back_to_products(self):
        shop = object.__new__(Shopify)
        v = copy.deepcopy(BASE)
        product = v.pop("product")
        page = lambda nodes, more=False, cursor=None: {
            "nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": cursor}}
        product["variants"] = page([v], True, "next")
        v2 = {**v, "id": "gid://shopify/ProductVariant/12346"}
        def query(q, variables=None):
            if "shop {" in q:
                return {"shop":{"currencyCode":"HUF","taxesIncluded":True,"primaryDomain":{"host":"igenyesotthon.hu"}}}
            if "query BianoVariants" in q:
                self.assertNotIn("product_status", q)
                return {"productVariants": page([])}
            if "query BianoProducts" in q:
                return {"products": page([product])}
            if "query BianoProductVariants" in q:
                self.assertEqual(variables["after"], "next")
                return {"product":{"variants": page([v2])}}
            self.fail(q)
        shop.query = query
        rows = list(shop.variants(CFG))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["product"]["title"], BASE["product"]["title"])

    def test_basics(self):
        r, reason = candidate(copy.deepcopy(BASE), CFG)
        self.assertIsNone(reason)
        self.assertEqual(r["id"], "12345")
        self.assertEqual(r["price"], "12990.00")
        self.assertIn("?variant=12345", r["url"])
        self.assertEqual(r["ean"], "4006381333931")
        self.assertEqual(r["delivery"], 7)

    def test_filters(self):
        for key, value in (("inventoryQuantity", 0), ("availableForSale", False), ("price", "1000"), ("price", "5000")):
            v = copy.deepcopy(BASE)
            v[key] = value
            self.assertIsNone(candidate(v, CFG)[0])
        for key, value in (("status", "DRAFT"), ("onlineStoreUrl", None), ("tags", ["biano-kizar"]), ("isGiftCard", True)):
            v = copy.deepcopy(BASE)
            v["product"][key] = value
            self.assertIsNone(candidate(v, CFG)[0])

    def test_limit_manual_priority(self):
        cfg = copy.deepcopy(CFG)
        cfg["maximum_items"] = 1
        v = copy.deepcopy(BASE)
        v["id"] = "gid://shopify/ProductVariant/12346"
        v["product"]["tags"] = ["biano"]
        rows, _, eligible = select([BASE, v], cfg)
        self.assertEqual(eligible, 2)
        self.assertEqual(rows[0]["id"], "12346")

    def test_unlimited_all_categories_above_threshold(self):
        cfg = copy.deepcopy(CFG)
        self.assertIsNone(cfg["maximum_items"])
        variants = []
        for i in range(160):
            v = copy.deepcopy(BASE)
            v["id"] = f"gid://shopify/ProductVariant/{2000+i}"
            v["price"] = "5000.01"
            v["product"]["vendor"] = "Any vendor"
            v["product"]["title"] = "Szalvéta"
            v["product"]["productType"] = "Egyéb"
            variants.append(v)
        rows, _, eligible = select(variants, cfg)
        self.assertEqual(len(rows), 160)
        self.assertEqual(eligible, 160)
        variants[0]["price"] = "5000"
        self.assertIsNone(candidate(variants[0], cfg)[0])

    def test_brand_reservations(self):
        cfg = copy.deepcopy(CFG)
        cfg["maximum_items"] = 3
        cfg["preferred_vendor_groups"] = {
            "Easy Life": {"aliases": ["Easy Life Design"], "reserved_items": 20},
            "Duo Gift": {"aliases": ["DuoGift"], "reserved_items": 20}}
        rows = []
        for i, vendor in enumerate(["Unrelated", "Easy Life Design", "DuoGift", "Other"]):
            v = copy.deepcopy(BASE)
            v["id"] = f"gid://shopify/ProductVariant/{200+i}"
            v["product"]["vendor"] = vendor
            v["product"]["title"] = "Tiffany lámpa" if vendor in ("Unrelated", "Other") else "Porcelán étkészlet"
            v["product"]["productType"] = "Étkészlet"
            rows.append(v)
        result, _, eligible = select(rows, cfg)
        self.assertEqual(eligible, 4)
        self.assertEqual({r["vendor"] for r in result}, {"Unrelated", "Easy Life Design", "DuoGift"})
        rows[1]["inventoryQuantity"] = 0
        self.assertIsNone(candidate(rows[1], cfg)[0])

    def test_shipping_and_vendor_exclusions(self):
        for vendor, days in [("Mauro Ferretti",14), ("Clayre&Eef NL",30), ("Mauro Ferretti HU",7), ("Cortimex",7), ("Easy Life Design",7)]:
            v = copy.deepcopy(BASE)
            v["product"]["vendor"] = vendor
            row, _ = candidate(v, CFG)
            self.assertEqual(row["delivery"], days)
        for vendor in ["SZELMOB", "Fridolin"]:
            v = copy.deepcopy(BASE)
            v["product"]["vendor"] = vendor
            row, reason = candidate(v, CFG)
            self.assertIsNone(row)
            self.assertEqual(reason, "kizart marka")

    def test_xml_and_delivery_guard(self):
        cfg = copy.deepcopy(CFG)
        cfg["stock_delivery_days"] = None
        row, _ = candidate(BASE, cfg)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "biano.xml"
            with self.assertRaises(RuntimeError):
                xml_file([row], f, True)
            self.assertFalse(f.exists())
            cfg["vendor_delivery_days"]["Cortimex"] = 7
            row, _ = candidate(BASE, cfg)
            xml_file([row], f, True)
            root = ET.parse(f)
            self.assertEqual(root.findtext("SHOPITEM/DESCRIPTION"), BASE["product"]["description"])
            self.assertEqual(root.findtext("SHOPITEM/DELIVERY_DATE"), "7")
            self.assertEqual(root.findtext("SHOPITEM/PARAM/VAL"), "140x180 cm")
            original = f.read_bytes()
            with self.assertRaises(RuntimeError):
                xml_file([], f, True)
            self.assertEqual(f.read_bytes(), original)

    def test_barcode(self):
        self.assertEqual(valid_ean("4006381333932"), "")
        self.assertEqual(valid_ean("not-an-ean"), "")

if __name__ == "__main__":
    unittest.main()
