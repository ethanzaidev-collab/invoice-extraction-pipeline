"""Take the parts of Intuit's schema that the adapter uses, for the contract test.

    python tools/quickbooks_schema.py

Downloads Finance.xsd and IntuitBaseTypes.xsd from Intuit's own Java SDK (Apache License 2.0)
at one fixed commit and writes the field names, types and allowed values of the entities we
send to tests/contract/quickbooks_types.json.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

COMMIT = "032340fa8d10abe4e0ae36b03876d2496376f309"
FILES = {name: f"https://raw.githubusercontent.com/intuit/QuickBooks-V3-Java-SDK/{COMMIT}/ipp-v3-java-data/src/main/xsd/{name}" for name in ("Finance.xsd", "IntuitBaseTypes.xsd")}
WANTED = ("Bill", "VendorCredit", "PurchaseByVendor", "Transaction", "IntuitEntity", "Line", "AccountBasedExpenseLineDetail")
ENUMS = ("LineDetailTypeEnum", "GlobalTaxCalculationEnum")
XS = "{http://www.w3.org/2001/XMLSchema}"
TARGET = Path(__file__).resolve().parent.parent / "tests" / "contract" / "quickbooks_types.json"


def main() -> None:
    types: dict[str, ET.Element] = {}
    digests = {}
    for name, url in FILES.items():
        with urllib.request.urlopen(url, timeout=60) as answer:
            data = answer.read()
        digests[name] = hashlib.sha256(data).hexdigest()
        for node in ET.fromstring(data):
            if node.tag in (f"{XS}complexType", f"{XS}simpleType"):
                types.setdefault(node.get("name"), node)
    out = {"source": {"repository": "https://github.com/intuit/QuickBooks-V3-Java-SDK", "commit": COMMIT, "licence": "Apache-2.0", "sha256": digests}, "types": {}, "enums": {}}
    for name in WANTED:
        node = types[name]
        extension = node.find(f".//{XS}extension")
        fields = {}
        for element in node.iter(f"{XS}element"):
            key = element.get("name") or element.get("ref")
            fields[key] = {"type": (element.get("type") or key).removeprefix("xs:"), "many": element.get("maxOccurs") == "unbounded"}
        out["types"][name] = {"extends": extension.get("base") if extension is not None else None, "fields": fields}
    for name in ENUMS:
        out["enums"][name] = [x.get("value") for x in types[name].iter(f"{XS}enumeration")]
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(TARGET, {name: len(x["fields"]) for name, x in out["types"].items()})


if __name__ == "__main__":
    main()
