"""Build tracker.xlsx, the spreadsheet for deals (CLAUDE.md, step 7)."""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

PATH = Path(__file__).parent / "tracker.xlsx"

DEAL_HEADERS = [
    "Date_seen", "Source", "URL", "Model_key", "Ask_price", "H_at_seen", "P_max",
    "Decision", "Bought (Y/N)", "Buy_price", "Buy_date", "Checks_passed (Y/N)",
    "Cash_costs", "Hours", "Sell_price", "Sell_date", "Days_held", "Time_cost",
    "Profit", "Disc_vs_H", "ISO_week",
]
# Columns Q to U of the Deals sheet; {r} is the row number.
DEAL_FORMULAS = {
    "Q": '=IF(OR(P{r}="",K{r}=""),"",P{r}-K{r})',
    "R": '=IF(N{r}="","",N{r}*Settings!$B$1)',
    "S": '=IF(O{r}="","",O{r}-J{r}-M{r}-R{r})',
    "T": '=IF(OR(E{r}="",F{r}=""),"",1-E{r}/F{r})',
    # Excel needs the _xlfn. prefix in the file; it shows the formula as ISOWEEKNUM.
    "U": '=IF(A{r}="","",_xlfn.ISOWEEKNUM(A{r}))',
}
WEEKLY_HEADERS = ["Week", "Seen", "BuyCheck", "Bought", "Profit", "Avg_days", "Avg_hours"]
WEEKLY_FORMULAS = {
    "B": "=COUNTIFS(Deals!$U:$U,A{r})",
    "C": '=COUNTIFS(Deals!$U:$U,A{r},Deals!$H:$H,"BUY-CHECK")',
    "D": '=COUNTIFS(Deals!$U:$U,A{r},Deals!$I:$I,"Y")',
    "E": "=SUMIFS(Deals!$S:$S,Deals!$U:$U,A{r})",
    "F": '=IFERROR(AVERAGEIFS(Deals!$Q:$Q,Deals!$U:$U,A{r}),"")',
    "G": '=IFERROR(AVERAGEIFS(Deals!$N:$N,Deals!$U:$U,A{r}),"")',
}
WEEKS = [51, 52, 53, 1, 2, 3, 4, 5, 6, 7, 8]


def add_header(sheet, headers):
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        sheet.column_dimensions[cell.column_letter].width = max(12, len(cell.value) + 2)
    sheet.freeze_panes = "A2"


def build():
    book = Workbook()

    settings = book.active
    settings.title = "Settings"
    settings.append(["Rate_eur_per_hour", 10])
    settings.column_dimensions["A"].width = 20

    deals = book.create_sheet("Deals")
    add_header(deals, DEAL_HEADERS)
    for r in range(2, 201):
        for column, formula in DEAL_FORMULAS.items():
            deals[f"{column}{r}"] = formula.format(r=r)
        for column in "AKP":
            deals[f"{column}{r}"].number_format = "dd.mm.yyyy"
        deals[f"T{r}"].number_format = "0.0%"

    weekly = book.create_sheet("Weekly")
    add_header(weekly, WEEKLY_HEADERS)
    for r, week in enumerate(WEEKS, start=2):
        weekly[f"A{r}"] = week
        for column, formula in WEEKLY_FORMULAS.items():
            weekly[f"{column}{r}"] = formula.format(r=r)

    return book


def main(path=PATH):
    if path.exists():  # never overwrite the deals already typed in
        print(f"{path.name} already exists, so nothing was changed.")
        return
    build().save(path)
    print(f"Created {path.name}")


if __name__ == "__main__":
    main()
