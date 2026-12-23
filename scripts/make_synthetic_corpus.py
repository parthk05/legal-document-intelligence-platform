"""Generate synthetic Indian contracts into data/corpus/synthetic/.

Everything here is invented (no real parties or people), so it is safe to use
with hosted models. Each contract has deliberately planted risk items; the
planted facts are written to <name>.truth.json so they can seed gold labels.

Outputs
  5 digital PDFs   lease, NDA, vendor agreement, employment, loan
  2 scanned PDFs   image-only copies of the NDA and the lease (skewed, noisy)
  1 Hindi PDF      one page of a Hindi rent agreement (needs a Devanagari font)
  1 DOCX           the vendor agreement, to exercise the DOCX path later

Needs LibreOffice (soffice), pypdfium2 and Pillow: run it in the worker image.

    docker compose --profile app run --rm --no-deps \
        -v ./scripts:/scripts -v ./data:/data worker \
        python /scripts/make_synthetic_corpus.py [/data/corpus/synthetic]
"""

from __future__ import annotations

import html
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter

CSS = (
    "body{font-family:'Noto Serif','DejaVu Serif',serif;font-size:11.5pt;line-height:1.5}"
    "h1{text-align:center;font-size:15pt}h2{font-size:12pt;margin-top:14pt}"
    "p{text-align:justify}"
)

# name -> (title, preamble, [(heading, text)], planted facts)
CONTRACTS: dict[str, tuple[str, str, list[tuple[str, str]], dict[str, str]]] = {
    "lease": (
        "Leave and Licence Agreement",
        "This Agreement is made at Pune on 1 April 2026 between Mr. Anil Deshmukh Rao "
        "(the Licensor) and Zenith Retail Private Limited (the Licensee).",
        [
            (
                "1. Premises",
                "The Licensor grants the Licensee a licence to use Shop No. 4, "
                "Ground Floor, Kalpataru Arcade, Baner Road, Pune, admeasuring 850 square feet.",
            ),
            (
                "2. Term",
                "The licence runs for 60 months from 1 April 2026. After 11 months "
                "the Licensee may not terminate for any reason (lock-in period).",
            ),
            (
                "3. Licence fee",
                "The monthly fee is Rs. 1,20,000, increasing by 15% every "
                "12 months. The security deposit is Rs. 12,00,000, refundable without interest.",
            ),
            (
                "4. Termination",
                "The Licensor may terminate on 7 days' notice at its sole "
                "discretion. The Licensee must give 6 months' notice.",
            ),
            (
                "5. Stamp duty",
                "Stamp duty and registration charges are borne entirely by the Licensee.",
            ),
            (
                "6. Governing law",
                "This Agreement is governed by Indian law. Courts at "
                "Pune have exclusive jurisdiction.",
            ),
        ],
        {
            "lock_in_months": "11",
            "licensor_notice_days": "7",
            "escalation_pct": "15",
            "deposit_interest": "none",
            "stamp_duty_payer": "licensee",
        },
    ),
    "nda": (
        "Mutual Non-Disclosure Agreement",
        "This Agreement is made on 12 May 2026 between Orchid Software Private Limited, "
        "Bengaluru, and Kavya Analytics LLP, Mumbai.",
        [
            (
                "1. Confidential information",
                "Confidential Information means all information "
                "disclosed by either party, in any form, whether or not marked confidential.",
            ),
            (
                "2. Duty",
                "Each party shall keep Confidential Information secret and use it only "
                "to evaluate a possible business relationship.",
            ),
            ("3. Term", "The obligations of confidentiality continue in perpetuity."),
            (
                "4. Remedies",
                "The Receiving Party shall indemnify the Disclosing Party for all "
                "losses, without any cap on liability.",
            ),
            (
                "5. Governing law",
                "Indian law applies. Disputes go to arbitration in Delhi "
                "under the Arbitration and Conciliation Act, 1996, before a sole arbitrator "
                "appointed by the Disclosing Party.",
            ),
        ],
        {
            "confidentiality_term": "perpetual",
            "liability_cap": "none",
            "arbitrator_appointment": "one-sided",
        },
    ),
    "vendor": (
        "Master Services Agreement",
        "This Agreement is made on 3 June 2026 between Sahyadri Foods Limited (the Customer) "
        "and BrightPath IT Services Private Limited (the Vendor).",
        [
            ("1. Services", "The Vendor shall provide the managed IT services in Schedule A."),
            (
                "2. Fees",
                "The Customer shall pay each invoice within 90 days of receipt. "
                "Late payments bear no interest.",
            ),
            (
                "3. Term and renewal",
                "The initial term is 24 months. The Agreement renews "
                "automatically for successive 24-month terms unless the Customer gives written "
                "notice at least 180 days before expiry.",
            ),
            (
                "4. Limitation of liability",
                "The Vendor's total liability is limited to the "
                "fees paid in the previous one month.",
            ),
            (
                "5. Data protection",
                "The Vendor may process personal data of the Customer's "
                "employees for any purpose it considers appropriate.",
            ),
            ("6. Assignment", "The Vendor may assign this Agreement without consent."),
            ("7. Governing law", "Indian law applies; courts at Mumbai have jurisdiction."),
        ],
        {
            "payment_days": "90",
            "auto_renewal_term_months": "24",
            "renewal_notice_days": "180",
            "liability_cap": "one month of fees",
            "dpdp_purpose_limitation": "missing",
        },
    ),
    "employment": (
        "Employment Agreement",
        "This Agreement is made on 20 June 2026 between Nimbus Logistics Private Limited "
        "and Ms. Meera Iyer Nair (the Employee).",
        [
            (
                "1. Position",
                "The Employee is appointed Senior Manager, Operations, at "
                "Hyderabad, on a monthly salary of Rs. 1,85,000.",
            ),
            (
                "2. Probation",
                "The probation period is 12 months and may be extended by the "
                "Company at its discretion.",
            ),
            (
                "3. Notice",
                "After confirmation, either party may end employment on 90 days' "
                "notice, but the Company may pay salary in lieu while the Employee must serve "
                "the full notice period.",
            ),
            (
                "4. Non-compete",
                "For 3 years after leaving, the Employee shall not work for "
                "any business in India that competes with the Company.",
            ),
            (
                "5. Bond",
                "If the Employee resigns within 24 months, she shall pay Rs. 5,00,000 "
                "as training cost.",
            ),
            ("6. Governing law", "Indian law applies; courts at Hyderabad have jurisdiction."),
        ],
        {
            "probation_months": "12",
            "non_compete_years": "3",
            "non_compete_scope": "India",
            "bond_amount": "500000",
            "bond_months": "24",
        },
    ),
    "loan": (
        "Term Loan Agreement",
        "This Agreement is made on 2 July 2026 between Karnataka Agri Credit Limited "
        "(the Lender) and Hosur Cold Storage Private Limited (the Borrower).",
        [
            ("1. Facility", "The Lender grants a term loan of Rs. 2,50,00,000."),
            (
                "2. Interest",
                "Interest is charged at 14% per annum, reset by the Lender at any time on notice.",
            ),
            (
                "3. Default interest",
                "On default, a penal rate of 36% per annum applies to "
                "the whole outstanding amount.",
            ),
            (
                "4. Security",
                "The Borrower mortgages its cold storage plant at Hosur and "
                "gives a personal guarantee of its directors, unlimited in amount.",
            ),
            (
                "5. Prepayment",
                "Prepayment is allowed only with a charge of 8% of the amount prepaid.",
            ),
            (
                "6. Events of default",
                "The Lender may recall the loan on demand if, in its "
                "opinion, the Borrower's prospects have deteriorated.",
            ),
            ("7. Governing law", "Indian law applies; courts at Bengaluru have jurisdiction."),
        ],
        {
            "interest_pct": "14",
            "penal_interest_pct": "36",
            "prepayment_charge_pct": "8",
            "guarantee": "unlimited personal",
            "recall_on_opinion": "yes",
        },
    ),
}

HINDI = (
    "किराया अनुबंध",
    "यह अनुबंध दिनांक 1 अप्रैल 2026 को श्री राजेश कुमार शर्मा (मकान मालिक) और श्रीमती सुनीता वर्मा "
    "(किरायेदार) के बीच, मकान संख्या 14, गांधी नगर, जयपुर के संबंध में किया गया है।",
    [
        ("1. किराया", "मासिक किराया 18,000 रुपये है, जो प्रत्येक माह की 5 तारीख तक देय होगा।"),
        ("2. अवधि", "यह अनुबंध 11 माह के लिए मान्य है।"),
        ("3. सुरक्षा जमा", "किरायेदार 54,000 रुपये सुरक्षा जमा के रूप में देगा, जो बिना ब्याज के लौटाई जाएगी।"),
        ("4. समाप्ति", "मकान मालिक 15 दिन के नोटिस पर अनुबंध समाप्त कर सकता है।"),
    ],
    {"monthly_rent": "18000", "term_months": "11", "landlord_notice_days": "15"},
)


def to_html(title: str, preamble: str, clauses: list[tuple[str, str]], lang: str = "en") -> str:
    body = "".join(f"<h2>{html.escape(h)}</h2><p>{html.escape(t)}</p>" for h, t in clauses)
    return (
        f"<!DOCTYPE html><html lang='{lang}'><head><meta charset='utf-8'>"
        f"<style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(preamble)}</p>{body}</body></html>"
    )


def soffice(src: Path, fmt: str, outdir: Path) -> Path:
    """Convert with LibreOffice headless. A private profile avoids lock clashes."""
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                "soffice",
                f"-env:UserInstallation=file://{profile}",
                "--headless",
                "--convert-to",
                fmt,
                "--outdir",
                str(outdir),
                str(src),
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
    return outdir / f"{src.stem}.{fmt.split(':')[0]}"


def scan(pdf: Path, out: Path, seed: int) -> None:
    """Make an image-only PDF that looks scanned: 200 dpi, skew, blur, noise."""
    rng = random.Random(seed)
    pages: list[Image.Image] = []
    for page in pdfium.PdfDocument(str(pdf)):
        img = page.render(scale=200 / 72).to_pil().convert("L")
        img = img.rotate(rng.uniform(-1.2, 1.2), expand=False, fillcolor=255)
        img = img.filter(ImageFilter.GaussianBlur(0.6))
        px = img.load()
        assert px is not None
        for _ in range(img.width * img.height // 150):
            x, y = rng.randrange(img.width), rng.randrange(img.height)
            px[x, y] = max(0, int(px[x, y]) - rng.randrange(40, 120))
        pages.append(img)
    pages[0].save(out, "PDF", resolution=200, save_all=True, append_images=pages[1:])


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/corpus/synthetic")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        for name, (title, pre, clauses, truth) in CONTRACTS.items():
            src = tmp / f"{name}.html"
            src.write_text(to_html(title, pre, clauses), encoding="utf-8")
            pdf = soffice(src, "pdf:writer_web_pdf_Export", tmp)
            shutil.copy(pdf, out / f"{name}.pdf")
            (out / f"{name}.truth.json").write_text(
                json.dumps({"title": title, "planted": truth}, indent=2), encoding="utf-8"
            )
            print("wrote", out / f"{name}.pdf")
        for i, name in enumerate(["nda", "lease"]):
            scan(out / f"{name}.pdf", out / f"{name}_scanned.pdf", seed=i)
            shutil.copy(out / f"{name}.truth.json", out / f"{name}_scanned.truth.json")
            print("wrote", out / f"{name}_scanned.pdf")
        title, pre, clauses, truth = HINDI
        src = tmp / "rent_hindi.html"
        src.write_text(to_html(title, pre, clauses, "hi"), encoding="utf-8")
        shutil.copy(soffice(src, "pdf:writer_web_pdf_Export", tmp), out / "rent_hindi.pdf")
        (out / "rent_hindi.truth.json").write_text(
            json.dumps({"title": title, "planted": truth}, indent=2), encoding="utf-8"
        )
        # DOCX of the vendor agreement: HTML -> docx via LibreOffice.
        vendor = tmp / "vendor.html"
        docx = soffice(vendor, "docx:MS Word 2007 XML", tmp)
        shutil.copy(docx, out / "vendor.docx")
        print("wrote", out / "rent_hindi.pdf", "and", out / "vendor.docx")
    (out / "LICENCE.txt").write_text(
        "Synthetic documents generated by scripts/make_synthetic_corpus.py.\n"
        "All parties and facts are invented. No real person or firm is described.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
