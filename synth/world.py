"""The fictional world the invoices come from: one buyer, fourteen vendors.

Every name here is invented. Web domains use the reserved ``.example`` ending and bank
accounts use the country code ``XX``, which no bank has. Their check digits are valid, so
the checksum test in the pipeline has something real to verify.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BUYER = {
    "name": "Quillfennel Interiors Inc.",
    "address": ["Suite 000, 1 Sample Street", "Exampleton, ZZ 00000"],
    "email": "ap@quillfennel.example",
    "base_currency": "USD",
}


def iban(bank: str, account: str) -> str:
    """A made-up account number with valid ISO 13616 check digits and country code XX."""
    body = f"{bank}{account}"
    digits = "".join(str(int(c, 36)) for c in body + "XX00")
    return f"XX{98 - int(digits) % 97:02d}{body}"


def spaced(account: str) -> str:
    return " ".join(account[i : i + 4] for i in range(0, len(account), 4))


@dataclass(frozen=True)
class Vendor:
    id: str
    layout: str
    name: str
    country: str
    currency: str
    lang: str
    tax_id: str
    address: tuple[str, ...]
    bank_account: str
    terms_days: int
    number_format: str  # e.g. "INV-{year}-{n:05d}"
    tax_rates: tuple[str, ...]  # the first one is the main rate
    items: tuple[tuple[str, str, str], ...]  # description, lowest and highest unit price
    held_out: bool = False
    aliases: tuple[str, ...] = field(default=())

    @property
    def slug(self) -> str:
        return self.name.split()[0].lower()

    @property
    def domain(self) -> str:
        return f"{self.slug}.example"


VENDORS: tuple[Vendor, ...] = (
    Vendor(
        "V01", "L01", "Wrenmoot Timber Co.", "US", "USD", "en", "00-1000001",
        ("100 Placeholder Road", "Mockville, ZZ 00001"),
        iban("TEST", "00000000001001"), 30, "WT-{n:05d}", ("8.25",),
        (
            ("White oak board, 8 ft", "38", "96"), ("Walnut veneer sheet", "54", "140"),
            ("Birch plywood 18 mm", "41", "88"), ("Pine batten 2x1", "3.10", "8.40"),
            ("Maple edge banding, 50 m", "17", "33"), ("MDF panel, moisture resistant", "29", "61"),
            ("Ash handrail section", "62", "155"), ("Cedar cladding, per sq ft", "4.80", "11.90"),
        ),
    ),
    Vendor(
        "V02", "L02", "Ostrapeak Fasteners Inc.", "US", "USD", "en", "00-1000002",
        ("22 Nowhere Industrial Park", "Fauxborough, ZZ 00002"),
        iban("TEST", "00000000002002"), 30, "{n:07d}", ("6.50",),
        (
            ("Hex bolt M8 x 40, box of 100", "11.20", "24.60"), ("Wood screw 5 x 60, box of 200", "8.90", "17.75"),
            ("Threaded rod M10, 1 m", "2.35", "6.10"), ("Wall anchor, nylon, bag of 50", "4.15", "9.80"),
            ("Steel bracket 90 deg", "1.95", "5.45"), ("Washer M8, bag of 250", "5.60", "9.95"),
            ("Rivet gun, professional", "88", "146"), ("Concealed hinge, soft close", "3.70", "8.25"),
        ),
    ),
    Vendor(
        "V03", "L03", "Vellorwick Lighting Ltd", "GB", "GBP", "en", "GB000000003",
        ("Unit 0, Imaginary Trading Estate", "Fictown ZZ0 0ZZ"),
        iban("TEST", "00000000003003"), 30, "VL{year}/{n:04d}", ("20",),
        (
            ("Pendant lamp, brushed brass", "118", "264"), ("LED strip 5 m, warm white", "24", "57"),
            ("Track spotlight, black", "39", "82"), ("Dimmer module, 2 channel", "46", "93"),
            ("Wall sconce, frosted glass", "64", "138"), ("Emergency exit luminaire", "71", "129"),
            ("Driver 24 V 100 W", "28", "49"), ("Floor lamp, tripod", "149", "315"),
        ),
    ),
    Vendor(
        "V04", "L04", "Murrowfenn Paints Ltd", "GB", "GBP", "en", "GB000000004",
        ("5 Pretend Lane", "Madeupham ZZ0 4ZZ"),
        iban("TEST", "00000000004004"), 14, "MP-{year}-{n:04d}", ("20", "5"),
        (
            ("Matt emulsion 10 L, chalk white", "42", "78"), ("Satinwood 2.5 L, slate", "27", "48"),
            ("Masonry paint 10 L", "51", "83"), ("Primer, water based, 5 L", "31", "56"),
            ("Insulating wall lining, roll", "36", "74"), ("Roller set, 9 inch", "8.40", "16.90"),
            ("Masking film, 20 m", "4.25", "9.60"), ("Draught sealant, energy saving", "6.80", "12.40"),
        ),
    ),
    Vendor(
        "V05", "L05", "Nordquarl Stahlbau GmbH", "DE", "EUR", "de", "DE000000005",
        ("Musterweg 5", "00000 Beispielstadt"),
        iban("TEST", "00000000005005"), 30, "RE-{year}-{n:04d}", ("19",),
        (
            ("Stahlwinkel, verzinkt", "8.90", "21.50"), ("Kantprofil 3 m, pulverbeschichtet", "46", "98"),
            ("Geländerpfosten Edelstahl", "74", "169"), ("Schraubensatz groß", "17.40", "39.90"),
            ("Träger HEA 120, Zuschnitt", "138", "322"), ("Lochblech 2 mm", "33", "71"),
            ("Montagearbeiten, Stunde", "58", "79"), ("Türbeschlag, gebürstet", "41", "86"),
        ),
    ),
    Vendor(
        "V06", "L06", "Fennowick Textiles Ltd", "GB", "GBP", "en", "GB000000006",
        ("The Old Notional Mill", "Inventshire ZZ0 6ZZ"),
        iban("TEST", "00000000006006"), 30, "F{n:05d}", ("20", "0"),
        (
            ("Linen drapery fabric, per m", "19.50", "44"), ("Wool upholstery cloth, per m", "38", "92"),
            ("Blackout lining, per m", "7.80", "15.20"), ("Children's fire-safe curtain", "48", "86"),
            ("Velvet, bottle green, per m", "29", "63"), ("Curtain heading tape, roll", "11.40", "22.70"),
            ("Trimming cord, 25 m", "14.60", "31"), ("Fabric cutting service", "12", "28"),
        ),
    ),
    Vendor(
        "V07", "L07", "Kestrelby Couriers Pte. Ltd.", "SG", "SGD", "en", "M0-0000007-0",
        ("7 Specimen Avenue #00-07", "Singapore 000007"),
        iban("TEST", "00000000007007"), 14, "KC{n:06d}", ("9",),
        (
            ("Same-day delivery, zone A", "18", "34"), ("Same-day delivery, zone B", "26", "49"),
            ("Pallet transfer to site", "92", "185"), ("Fragile handling surcharge", "9.50", "22"),
            ("After-hours collection", "31", "64"), ("Document run, city", "11", "19"),
            ("Waiting time, per 15 min", "8.75", "14.25"), ("Two-person lift", "55", "110"),
        ),
    ),
    Vendor(
        "V08", "L08", "Tallowquist Glassworks LLC", "US", "USD", "en", "00-1000008",
        ("8 Hypothetical Drive", "Notatown, ZZ 00008"),
        iban("TEST", "00000000008008"), 45, "TG-{yy}{n:04d}", ("7.00",),
        (
            ("Tempered panel 10 mm, cut to size", "142", "388"), ("Mirror, bevelled edge", "87", "214"),
            ("Shower screen hardware kit", "63", "131"), ("Glass shelf, 60 cm", "24", "52"),
            ("Acid-etched partition panel", "176", "420"), ("Silicone, clear, case of 12", "48", "79"),
            ("On-site measuring visit", "95", "160"), ("Replacement pane, laminated", "118", "266"),
        ),
    ),
    Vendor(
        "V09", "L09", "Pexforth Office Supply Inc.", "US", "USD", "en", "00-1000009",
        ("900 Dummy Boulevard", "Standinburg, ZZ 00009"),
        iban("TEST", "00000000009009"), 30, "PX{n:08d}", ("8.875",),
        (
            ("Copy paper, case of 10 reams", "39.90", "58.50"), ("Task chair, mesh back", "138", "289"),
            ("Whiteboard 120 x 90", "72", "134"), ("Toner cartridge, black", "64", "118"),
            ("Archive box, pack of 20", "26.40", "41.80"), ("Desk organiser", "12.95", "27.50"),
            ("Label printer tape", "8.20", "15.90"), ("Standing desk frame", "229", "415"),
        ),
    ),
    Vendor(
        "V10", "L10", "Cobbleray Plumbing Parts Pte. Ltd.", "SG", "SGD", "en", "M0-0000010-0",
        ("10 Example Crescent #00-10", "Singapore 000010"),
        iban("TEST", "00000000010010"), 30, "CPP/{year}/{n:05d}", ("9",),
        (
            ("Basin mixer, chrome", "86", "198"), ("Copper pipe 15 mm, 3 m", "21", "38"),
            ("PVC waste trap", "6.40", "13.80"), ("Pressure valve, brass", "29", "67"),
            ("Pipe insulation, 2 m", "3.85", "7.95"), ("Rain shower head, 250 mm", "112", "246"),
            ("Flexible hose, braided", "7.20", "15.60"), ("Sealant tape, box of 10", "9.10", "14.70"),
        ),
    ),
    Vendor(
        "V11", "L11", "Lindquarz Elektrik GmbH", "DE", "EUR", "de", "DE000000011",
        ("Platzhalterstraße 11", "00000 Musterhausen"),
        iban("TEST", "00000000011011"), 14, "{year}{n:05d}", ("19", "7"),
        (
            ("Unterputzdose, Packung à 25", "11.80", "24.90"), ("Leitungsschutzschalter B16", "6.70", "14.30"),
            ("Mantelleitung NYM-J 3x1,5, Ring", "48", "84"), ("Fachbuch Elektroinstallation", "29", "54"),
            ("Verteilerkasten, 24 Module", "61", "127"), ("Montage vor Ort, Stunde", "62", "84"),
            ("Steckdose, weiß", "4.95", "11.40"), ("Prüfprotokoll nach Vorlage", "45", "95"),
        ),
        held_out=True,
    ),
    Vendor(
        "V12", "L12", "Ambrevane Software Inc.", "US", "USD", "en", "00-1000012",
        ("Floor 0, 12 Fictional Plaza", "Placeholder Heights, ZZ 00012"),
        iban("TEST", "00000000012012"), 15, "AMB-{year}{month:02d}-{n:04d}", ("0",),
        (
            ("Floor-plan editor, team plan, seat", "24", "49"), ("Rendering credits, block of 500", "75", "150"),
            ("Priority support, monthly", "120", "290"), ("Storage add-on, 1 TB", "18", "36"),
            ("API access, monthly", "49", "99"), ("Onboarding session, remote", "180", "350"),
            ("Client portal, per project", "15", "32"), ("Audit log export add-on", "22", "45"),
        ),
        held_out=True,
    ),
    Vendor(
        "V13", "L13", "Hexmuir Tools Ltd", "GB", "GBP", "en", "GB000000013",
        ("13 Unreal Street", "Nullbridge ZZ0 3ZZ"),
        iban("TEST", "00000000013013"), 30, "HX.{n:06d}", ("20",),
        (
            ("Cordless drill 18 V, body only", "84", "169"), ("Mitre saw blade 216 mm", "22", "47"),
            ("Laser level, green beam", "129", "279"), ("Dust extractor hose, 4 m", "31", "58"),
            ("Router bit set, 12 piece", "44", "91"), ("Clamp, quick release, 600 mm", "13.50", "28"),
            ("Tool hire, day rate", "35", "95"), ("Battery 5.0 Ah", "57", "108"),
        ),
        held_out=True,
    ),
    Vendor(
        "V14", "L14", "Umberwhistle Cleaning Services Pte. Ltd.", "SG", "SGD", "en", "M0-0000014-0",
        ("14 Sample Link #00-14", "Singapore 000014"),
        iban("TEST", "00000000014014"), 7, "UCS-{n:04d}-{yy}", ("9",),
        (
            ("After-build clean, per room", "85", "190"), ("Window cleaning, interior", "48", "115"),
            ("Carpet shampoo, per sq m", "3.60", "8.20"), ("Debris removal, per trip", "120", "260"),
            ("Polishing, stone floor, per sq m", "6.50", "14.80"), ("Weekly showroom clean", "140", "285"),
            ("Consumables", "15", "46"), ("High-level dusting", "95", "210"),
        ),
        held_out=True,
    ),
)

BY_LAYOUT = {v.layout: v for v in VENDORS}
BY_ID = {v.id: v for v in VENDORS}
SEEN = tuple(v.layout for v in VENDORS if not v.held_out)
HELD_OUT = tuple(v.layout for v in VENDORS if v.held_out)
