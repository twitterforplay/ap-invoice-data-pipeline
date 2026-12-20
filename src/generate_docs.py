from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from fpdf import FPDF

from src.config import Settings
from src.logger import get_logger

logger = get_logger("ap_pipeline.generator")

TWO_PLACES = Decimal("0.01")
DEFAULT_VAT_RATE = Decimal("0.0700")
FIXED_PDF_TIMESTAMP = datetime(2026, 3, 1, 0, 0, 0, tzinfo=UTC)


@dataclass(frozen=True)
class VendorProfile:
    vendor_id: str
    vendor_name: str
    tax_id: str
    address: str
    bank_info: str


ACTIVE_VENDORS: list[VendorProfile] = [
    VendorProfile(
        "V001",
        "Siam Industrial Packaging Co., Ltd.",
        "0105560012341",
        "128/45 Rama III Rd., Yannawa, Bangkok 10120",
        "Kasikornbank PCL | Acc: 012-3-45678-9 | SWIFT: KASITHBK",
    ),
    VendorProfile(
        "V002",
        "Eastern Logistics & Freight Ltd.",
        "0105560023452",
        "88 Laem Chabang Industrial Estate, Chonburi 20230",
        "Bangkok Bank PCL | Acc: 234-5-67890-1 | SWIFT: BKKBTHBK",
    ),
    VendorProfile(
        "V003",
        "Metro Cloud & IT Services Co., Ltd.",
        "0105560034563",
        "19/F Exchange Tower, Sukhumvit Rd., Bangkok 10110",
        "Siam Commercial Bank | Acc: 405-2-11889-0 | SWIFT: SICOTHBK",
    ),
    VendorProfile(
        "V004",
        "AgroTech Chemical Supply Co., Ltd.",
        "0105560045674",
        "55/12 Phaholyothin Rd., Wang Noi, Ayutthaya 13170",
        "TMBThanachart Bank | Acc: 098-7-65432-1 | SWIFT: TMBKTHBK",
    ),
    VendorProfile(
        "V005",
        "Bangkok Precision Parts Co., Ltd.",
        "0105560056785",
        "302 Bangna-Trad KM.18, Bang Phli, Samut Prakan 10540",
        "Krungthai Bank PCL | Acc: 678-0-99112-3 | SWIFT: KRTHTHBK",
    ),
]

INACTIVE_VENDOR = VendorProfile(
    "V006",
    "Legacy Suspended Trading Co., Ltd.",
    "0105560099999",
    "99 Old Port Rd., Khlong Toei, Bangkok 10110",
    "Kasikornbank PCL | Acc: 999-9-00001-0 | SWIFT: KASITHBK",
)

LINE_ITEM_CATALOG: list[tuple[str, str, int, int]] = [
    ("Double-Wall Corrugated Export Cartons", "Box", 120, 450),
    ("Domestic 40ft Container Haulage (BKK-LCB)", "Trip", 4800, 12500),
    ("Managed Cloud Compute & DR Replication", "Node", 3500, 18000),
    ("Industrial Boiler Scale Inhibitor (25L Drum)", "Drum", 1850, 4200),
    ("CNC Machined 316L Stainless Valve Assembly", "Unit", 2400, 9600),
    ("Heavy-Duty Stretch Pallet Wrap Film", "Roll", 320, 890),
    ("Preventive ISO Calibration & Inspection", "Lot", 5500, 16500),
    ("RFID Warehouse Barcode Labels (5000/Roll)", "Pack", 950, 2600),
]


def quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _fmt_money(value: Any) -> str:
    try:
        dec = Decimal(str(value).replace(",", ""))
        return f"{dec:,.2f}"
    except Exception:
        return str(value)


def render_invoice_pdf(output_path: Path, payload: dict[str, Any]) -> bytes:
    """
    Renders a realistic corporate B2B Tax Invoice PDF with a native text layer
    and fixed CreationDate metadata for bit-for-bit deterministic SHA-256 hashing.
    """
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_creation_date(FIXED_PDF_TIMESTAMP)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Top Navy Banner
    pdf.set_fill_color(22, 48, 84)
    pdf.rect(0, 0, 210, 24, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(12, 6)
    pdf.set_font("Helvetica", style="B", size=17)
    pdf.cell(100, 8, "TAX INVOICE")
    pdf.set_xy(112, 7)
    pdf.set_font("Helvetica", style="", size=9)
    pdf.cell(86, 6, "ORIGINAL / ACCOUNTS PAYABLE DOCUMENT", align="R")
    pdf.set_xy(12, 14)
    pdf.set_font("Helvetica", style="", size=8)
    pdf.cell(100, 5, "Electronic Document Feed (e-Tax / Native Digital PDF)")

    # Reset text color
    pdf.set_text_color(30, 41, 59)

    # Left Column: Vendor Information
    y_top = 31
    pdf.set_xy(12, y_top)
    pdf.set_font("Helvetica", style="B", size=11)
    pdf.cell(100, 6, str(payload.get("vendor_name") or "Unknown Supplier"))

    pdf.set_font("Helvetica", style="", size=9)
    pdf.set_xy(12, y_top + 6)
    pdf.cell(100, 5, str(payload.get("vendor_address") or "Bangkok, Thailand"))
    pdf.set_xy(12, y_top + 11)
    pdf.cell(100, 5, f"Tax ID: {payload.get('vendor_tax_id') or 'N/A'}")
    if payload.get("vendor_id") is not None:
        pdf.set_xy(12, y_top + 16)
        pdf.set_font("Helvetica", style="B", size=9)
        pdf.cell(100, 5, f"Vendor ID: {payload['vendor_id']}")

    # Right Column: Invoice Metadata Box
    pdf.set_fill_color(245, 247, 250)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(118, y_top - 2, 80, 32, style="DF")

    meta_rows = [
        ("Invoice Number", payload.get("invoice_number")),
        ("PO Number", payload.get("po_number")),
        ("Invoice Date", payload.get("invoice_date")),
        ("Due Date", payload.get("due_date")),
        ("Currency", payload.get("currency")),
    ]
    curr_y = y_top
    for label, val in meta_rows:
        if val is not None:
            pdf.set_xy(121, curr_y)
            pdf.set_font("Helvetica", style="B", size=8.5)
            pdf.cell(74, 5.5, f"{label}: {val}")
            curr_y += 5.8

    # Bill To Block
    y_bill = 66
    pdf.set_fill_color(248, 250, 252)
    pdf.rect(12, y_bill, 186, 17, style="DF")
    pdf.set_xy(15, y_bill + 2)
    pdf.set_font("Helvetica", style="B", size=8.5)
    pdf.cell(180, 4.5, "BILL TO: ACME Enterprise Thailand Co., Ltd. (Accounts Payable Dept.)")
    pdf.set_xy(15, y_bill + 7)
    pdf.set_font("Helvetica", style="", size=8.5)
    pdf.cell(180, 4.5, "999 Silom Complex Tower, Bang Rak, Bangkok 10500 | Tax ID: 0105548000123")
    pdf.set_xy(15, y_bill + 11.5)
    pdf.cell(180, 4.5, f"Payment Terms: {payload.get('payment_terms', 'Net 30 Days')}")

    # Line Items Table Header
    y_table = 90
    pdf.set_xy(12, y_table)
    pdf.set_fill_color(22, 48, 84)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", style="B", size=9)
    col_widths = [12, 86, 16, 16, 26, 30]
    headers = ["No.", "Description", "Qty", "Unit", "Unit Price", "Line Total"]
    aligns = ["C", "L", "R", "C", "R", "R"]
    for w, h, a in zip(col_widths, headers, aligns, strict=True):
        pdf.cell(w, 8, h, border=1, align=a, fill=True)
    pdf.ln(8)

    # Line Items Rows
    pdf.set_text_color(30, 41, 59)
    pdf.set_font("Helvetica", style="", size=8.5)
    line_items = payload.get("line_items") or []
    for idx, item in enumerate(line_items, start=1):
        fill_row = idx % 2 == 0
        pdf.set_fill_color(248, 250, 252)
        pdf.set_x(12)
        pdf.cell(col_widths[0], 7.5, str(idx), border=1, align="C", fill=fill_row)
        pdf.cell(
            col_widths[1], 7.5, str(item["description"])[:46], border=1, align="L", fill=fill_row
        )
        pdf.cell(col_widths[2], 7.5, str(item["qty"]), border=1, align="R", fill=fill_row)
        pdf.cell(col_widths[3], 7.5, str(item["unit"]), border=1, align="C", fill=fill_row)
        pdf.cell(
            col_widths[4],
            7.5,
            _fmt_money(item["unit_price"]),
            border=1,
            align="R",
            fill=fill_row,
        )
        pdf.cell(
            col_widths[5],
            7.5,
            _fmt_money(item["line_total"]),
            border=1,
            align="R",
            fill=fill_row,
        )
        pdf.ln(7.5)

    # Financial Summary Box (Right-aligned, dedicated single lines for deterministic extraction)
    pdf.ln(6)
    summary_x = 122
    summary_rows = [
        ("Subtotal", payload.get("subtotal"), False),
        ("VAT Rate", payload.get("vat_rate"), False),
        ("VAT Amount", payload.get("vat_amount"), False),
        ("Total Amount", payload.get("total_amount"), True),
    ]
    for label, val, is_total in summary_rows:
        if val is None:
            continue
        pdf.set_x(summary_x)
        display_val = str(val) if label == "VAT Rate" else _fmt_money(val)
        if is_total:
            pdf.set_fill_color(22, 48, 84)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Helvetica", style="B", size=10)
            pdf.cell(76, 8.5, f"{label}: {display_val}", border=1, align="R", fill=True)
            pdf.set_text_color(30, 41, 59)
        else:
            pdf.set_fill_color(248, 250, 252)
            pdf.set_font("Helvetica", style="B", size=9)
            pdf.cell(76, 7, f"{label}: {display_val}", border=1, align="R", fill=True)
        pdf.ln(8.5 if is_total else 7)

    # Footer: Remittance & Audit Note
    pdf.set_y(-32)
    pdf.set_draw_color(203, 213, 225)
    pdf.line(12, pdf.get_y(), 198, pdf.get_y())
    pdf.ln(3)
    pdf.set_font("Helvetica", style="B", size=8)
    bank_info = payload.get("bank_info") or "Standard Corporate Wire Transfer"
    pdf.cell(0, 4.5, f"Remittance: {bank_info}")
    pdf.ln(4.5)
    pdf.set_font("Helvetica", style="", size=7.5)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(
        0,
        4.5,
        "System-generated digital tax invoice (e-Tax). Verify PO & Tax ID prior to AP posting.",
    )

    raw_bytes = bytes(pdf.output())
    output_path.write_bytes(raw_bytes)
    return raw_bytes


def render_invoice_json(output_path: Path, payload: dict[str, Any]) -> bytes:
    """Writes a deterministic UTF-8 LF ERP/EDI JSON invoice document."""
    edi_doc = {
        "schema_version": "1.0",
        "source_system": "ERP_EDI_AP_FEED",
        **{k: v for k, v in payload.items() if k not in {"vendor_address", "bank_info"}},
    }
    text = json.dumps(edi_doc, indent=2, ensure_ascii=False) + "\n"
    raw_bytes = text.encode("utf-8")
    output_path.write_bytes(raw_bytes)
    return raw_bytes


def _make_valid_payload(rng: random.Random, index: int) -> dict[str, Any]:
    vendor = ACTIVE_VENDORS[(index - 1) % len(ACTIVE_VENDORS)]
    inv_date = date(2026, 3, 1) + timedelta(days=rng.randint(0, 27))
    term_days = rng.choice([15, 30, 45])
    due_date = inv_date + timedelta(days=term_days)

    item_count = rng.randint(2, 4)
    chosen_items = rng.sample(LINE_ITEM_CATALOG, k=item_count)
    line_items: list[dict[str, Any]] = []
    subtotal = Decimal("0.00")

    for desc, unit, min_p, max_p in chosen_items:
        qty = rng.randint(1, 12)
        cents = Decimal(rng.choice(["0.00", "0.25", "0.50", "0.67", "0.89"]))
        unit_price = Decimal(rng.randint(min_p, max_p)) + cents
        line_total = quantize_money(unit_price * qty)
        subtotal += line_total
        line_items.append(
            {
                "description": desc,
                "qty": qty,
                "unit": unit,
                "unit_price": f"{unit_price:.2f}",
                "line_total": f"{line_total:.2f}",
            }
        )

    vat_amount = quantize_money(subtotal * DEFAULT_VAT_RATE)
    total_amount = subtotal + vat_amount

    return {
        "invoice_number": f"INV-2026-{index:04d}",
        "po_number": f"PO-2026-{3000 + index:04d}",
        "vendor_id": vendor.vendor_id,
        "vendor_name": vendor.vendor_name,
        "vendor_tax_id": vendor.tax_id,
        "vendor_address": vendor.address,
        "bank_info": vendor.bank_info,
        "invoice_date": inv_date.isoformat(),
        "due_date": due_date.isoformat(),
        "payment_terms": f"Net {term_days} Days",
        "currency": "THB",
        "line_items": line_items,
        "vat_rate": str(DEFAULT_VAT_RATE),
        "subtotal": f"{subtotal:.2f}",
        "vat_amount": f"{vat_amount:.2f}",
        "total_amount": f"{total_amount:.2f}",
    }


def generate_mock_batch(
    incoming_dir: Path,
    seed: int = 42,
    healthy: bool = False,
) -> dict[str, int]:
    """
    Generates a deterministic enterprise AP document batch in incoming_dir.

    Default batch (80 files — Option A: Red SLA Demo Anomaly Batch):
      - 62 valid invoices (34 PDF + 28 JSON) -> 77.50% pass rate
      -  3 exact byte duplicates             ->  3.75% duplicate rate
      - 15 quarantined failures (all 10 codes)-> 18.75% error rate (> 15% SLA breach)
    When healthy=True (113 files):
      - 95 valid invoices -> 13.27% error rate (< 15% SLA healthy)
    """
    incoming_dir.mkdir(parents=True, exist_ok=True)
    for existing in incoming_dir.iterdir():
        if existing.is_file() and not existing.name.startswith("."):
            existing.unlink()

    rng = random.Random(seed)
    valid_count = 95 if healthy else 62
    saved_valid: list[tuple[str, bytes, dict[str, Any]]] = []

    for idx in range(1, valid_count + 1):
        payload = _make_valid_payload(rng, idx)
        is_pdf = idx <= (valid_count // 2 + 3)
        ext = "pdf" if is_pdf else "json"
        fname = f"{idx:03d}_inv_{payload['vendor_id'].lower()}_{idx:04d}.{ext}"
        fpath = incoming_dir / fname
        raw = render_invoice_pdf(fpath, payload) if is_pdf else render_invoice_json(fpath, payload)
        saved_valid.append((ext, raw, payload))

    seq = valid_count

    def next_path(slug: str, ext: str) -> Path:
        nonlocal seq
        seq += 1
        return incoming_dir / f"{seq:03d}_{slug}.{ext}"

    # 1. DUPLICATE_FILE (3 exact byte copies under new filenames)
    next_path("exact_dup_resubmit_a", saved_valid[0][0]).write_bytes(saved_valid[0][1])
    next_path("exact_dup_resubmit_b", saved_valid[1][0]).write_bytes(saved_valid[1][1])
    next_path("exact_dup_resubmit_c", saved_valid[-1][0]).write_bytes(saved_valid[-1][1])

    # 2. DUPLICATE_INVOICE_ID (1 cross-format logical duplicate: PDF original resent as JSON)
    render_invoice_json(next_path("logical_dup_cross_format", "json"), dict(saved_valid[0][2]))

    # 3. UNSUPPORTED_FILE (2 files: .csv + 0-byte empty PDF)
    next_path("legacy_spreadsheet_export", "csv").write_text(
        "invoice_number,vendor_id,total_amount\nINV-CSV-01,V001,10700.00\n",
        encoding="utf-8",
        newline="\n",
    )
    next_path("corrupted_zero_byte", "pdf").write_bytes(b"")

    # 4. PARSE_ERROR (2 files: truncated JSON + corrupted PDF binary)
    next_path("truncated_payload", "json").write_text(
        '{"invoice_number": "INV-2026-9901", "vendor_id": "V001", "subtotal": ',
        encoding="utf-8",
        newline="\n",
    )
    next_path("corrupted_binary_stream", "pdf").write_bytes(
        b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nCORRUPTED_STREAM_NO_XREF"
    )

    # 5. MISSING_REQUIRED_FIELD (2 files)
    missing_pdf = _make_valid_payload(rng, 901)
    missing_pdf["invoice_number"] = None
    render_invoice_pdf(next_path("missing_inv_number", "pdf"), missing_pdf)

    missing_json = _make_valid_payload(rng, 902)
    del missing_json["vendor_id"]
    del missing_json["total_amount"]
    render_invoice_json(next_path("missing_vendor_and_total", "json"), missing_json)

    # 6. INVALID_DATE_LOGIC (2 files)
    reversed_dates = _make_valid_payload(rng, 903)
    reversed_dates["invoice_date"] = "2026-03-25"
    reversed_dates["due_date"] = "2026-03-10"
    render_invoice_pdf(next_path("due_before_invoice_date", "pdf"), reversed_dates)

    bad_calendar = _make_valid_payload(rng, 904)
    bad_calendar["invoice_date"] = "2026-02-30"
    render_invoice_json(next_path("invalid_calendar_date", "json"), bad_calendar)

    # 7. UNKNOWN_VENDOR (2 files: unregistered V999 + suspended V006)
    unknown_v = _make_valid_payload(rng, 905)
    unknown_v["vendor_id"] = "V999"
    unknown_v["vendor_name"] = "Unregistered Shadow Supplier Ltd."
    unknown_v["vendor_tax_id"] = "0105599999999"
    render_invoice_pdf(next_path("unregistered_vendor_v999", "pdf"), unknown_v)

    inactive_v = _make_valid_payload(rng, 906)
    inactive_v["vendor_id"] = INACTIVE_VENDOR.vendor_id
    inactive_v["vendor_name"] = INACTIVE_VENDOR.vendor_name
    inactive_v["vendor_tax_id"] = INACTIVE_VENDOR.tax_id
    render_invoice_json(next_path("suspended_vendor_v006", "json"), inactive_v)

    # 8. VAT_CALC_MISMATCH (1 PDF charging 10% VAT instead of 7%)
    bad_vat = _make_valid_payload(rng, 907)
    bad_vat["subtotal"] = "50000.00"
    bad_vat["vat_rate"] = "0.0700"
    bad_vat["vat_amount"] = "5000.00"
    bad_vat["total_amount"] = "55000.00"
    bad_vat["line_items"] = [
        {
            "description": "Industrial Control Panel Assembly",
            "qty": 2,
            "unit": "Unit",
            "unit_price": "25000.00",
            "line_total": "50000.00",
        }
    ]
    render_invoice_pdf(next_path("vat_overcharged_10pct", "pdf"), bad_vat)

    # 9. TOTAL_MISMATCH (1 JSON where subtotal + vat != total_amount)
    bad_total = _make_valid_payload(rng, 908)
    bad_total["subtotal"] = "30000.00"
    bad_total["vat_rate"] = "0.0700"
    bad_total["vat_amount"] = "2100.00"
    bad_total["total_amount"] = "35100.00"
    render_invoice_json(next_path("arithmetic_total_mismatch", "json"), bad_total)

    # 10. NEGATIVE_AMOUNT (1 JSON with negative amounts)
    neg_amt = _make_valid_payload(rng, 909)
    neg_amt["subtotal"] = "-20000.00"
    neg_amt["vat_amount"] = "-1400.00"
    neg_amt["total_amount"] = "-21400.00"
    render_invoice_json(next_path("negative_amount_invoice", "json"), neg_amt)

    # 11. COMPOUND MULTI-ERROR (1 PDF failing 4 rules simultaneously)
    multi_err = _make_valid_payload(rng, 910)
    multi_err["vendor_id"] = "V888"
    multi_err["vendor_name"] = "Untrusted Offshore Vendor Inc."
    multi_err["vendor_tax_id"] = "0105588888888"
    multi_err["invoice_date"] = "2026-03-28"
    multi_err["due_date"] = "2026-03-01"
    multi_err["subtotal"] = "40000.00"
    multi_err["vat_rate"] = "0.0700"
    multi_err["vat_amount"] = "4000.00"
    multi_err["total_amount"] = "49999.00"
    multi_err["line_items"] = [
        {
            "description": "Unverified Cross-Border Consulting Retainer",
            "qty": 1,
            "unit": "Lot",
            "unit_price": "40000.00",
            "line_total": "40000.00",
        }
    ]
    render_invoice_pdf(next_path("multi_error_compound_case", "pdf"), multi_err)

    summary = {
        "total_generated": seq,
        "expected_valid": valid_count,
        "expected_exact_duplicates": 3,
        "expected_quarantined": 15,
    }
    logger.info("Generated deterministic AP mock batch", extra={"context": summary})
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate deterministic mock AP invoice documents."
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument(
        "--healthy",
        action="store_true",
        help="Generate larger valid proportion so quarantine error rate stays under 15%%",
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    generate_mock_batch(settings.incoming_dir, seed=args.seed, healthy=args.healthy)


if __name__ == "__main__":
    main()
