"""Generate synthetic demo files (no real company data). Run: python data/make_sample_data.py"""
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent

sales = pd.DataFrame([
    ["S-1001", "2026-10-03", "sale", "Amman Tech Co", "", "electronics", 2500, 400],
    ["S-1002", "2026-10-08", "sale", "Zarqa Retail", "", "services", 1200, 192],
    ["S-1003", "2026-10-15", "sale", "Irbid Foods", "", "basic_food", 3000, 120],
    ["S-1004", "2026-10-21", "sale", "Gulf Imports LLC", "", "exports", 4500, 0],
    ["S-1005", "2026-11-02", "sale", "Aqaba Hotels", "", "consulting", 6000, 900],   # wrong stated tax
    ["S-1005", "2026-11-02", "sale", "Aqaba Hotels", "", "consulting", 6000, 900],   # exact duplicate
    ["S-1006", "2026-11-09", "sale", "Madaba Clinic", "", "medical", 800, 0],
    ["S-1007", "2026-11-18", "sale", "Salt Academy", "", "training workshops", 1500, 240],  # unknown category
    ["S-1008", "2026-11-25", "sale", "Jerash Market", "", "services", None, None],    # missing amount
], columns=["invoice_id", "date", "type", "party", "party_tax_id", "category", "amount", "stated_tax"])

purchases = pd.DataFrame([
    ["P-2001", "2026-10-05", "purchase", "Office World", "TX-55120", "office_supplies", 400, 64],
    ["P-2002", "2026-10-12", "purchase", "Cloud Hosting JO", "TX-88231", "services", 1000, 160],
    ["P-2003", "2026-10-30", "purchase", "Laptop Store", "", "electronics", 2000, 320],   # no supplier tax ID
    ["P-2004", "2026-11-07", "purchase", "Legal Advisors", "TX-11007", "consulting", 750, 120],
    ["P-2005", "2026-11-20", "purchase", "Office World", "TX-55120", "office_supplies", -150, -24],  # credit note
], columns=["invoice_id", "date", "type", "party", "party_tax_id", "category", "amount", "stated_tax"])

if __name__ == "__main__":
    sales.to_excel(HERE / "sample_sales_q4.xlsx", index=False)
    purchases.to_csv(HERE / "sample_purchases_q4.csv", index=False)
    (HERE / "corrupt_file.xlsx").write_bytes(b"this is not a real excel file")
    print("Sample files written to", HERE)
