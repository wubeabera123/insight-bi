"""Generate a sample HR dataset (250 employees of an Ethiopian company).

    python scripts/generate_employees.py    ->  backend/sample_data/employees.csv

A different domain from the sales data, to show that questions, suggestions and
charts adapt to whatever is uploaded. Fixed seed: always the same file.
"""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 7
OUT = Path(__file__).resolve().parent.parent / "sample_data" / "employees.csv"

DEPARTMENTS = {  # department: (headcount weight, base monthly salary ETB)
    "Finance": (3, 28000), "Human Resources": (2, 24000), "IT": (3, 35000),
    "Sales": (5, 22000), "Operations": (6, 18000), "Customer Service": (4, 15000),
}
BRANCHES = ["Addis Ababa HQ", "Hawassa", "Bahir Dar", "Adama", "Dire Dawa"]
TITLES = {
    "Finance": ["Accountant", "Senior Accountant", "Finance Manager"],
    "Human Resources": ["HR Officer", "Recruiter", "HR Manager"],
    "IT": ["Developer", "System Administrator", "IT Manager"],
    "Sales": ["Sales Representative", "Account Manager", "Sales Manager"],
    "Operations": ["Operations Officer", "Warehouse Supervisor", "Operations Manager"],
    "Customer Service": ["Call Center Agent", "Support Specialist", "Service Manager"],
}
FIRST = ["Abebe", "Almaz", "Bekele", "Biruk", "Dawit", "Eden", "Fikadu", "Genet", "Hana", "Kebede", "Liya", "Meron",
         "Mulugeta", "Rahel", "Samuel", "Selam", "Tigist", "Tsion", "Yared", "Yonas", "Zewditu", "Hirut", "Getachew", "Saba"]
LAST = ["Tadesse", "Haile", "Girma", "Alemu", "Bekele", "Mekonnen", "Tesfaye", "Wolde", "Assefa", "Desta", "Negash", "Kassa"]


def main() -> None:
    rng = random.Random(SEED)
    names = list(DEPARTMENTS)
    weights = [DEPARTMENTS[d][0] for d in names]
    rows = []
    for i in range(1, 251):
        dept = rng.choices(names, weights=weights)[0]
        level = rng.choices([0, 1, 2], weights=[70, 22, 8])[0]
        hire = date(2016, 1, 1) + timedelta(days=rng.randint(0, 3600))
        years = (date(2026, 12, 1) - hire).days / 365.25
        salary = round(DEPARTMENTS[dept][1] * (1, 1.45, 2.1)[level] * (1 + 0.03 * years) * rng.uniform(0.9, 1.1), -2)
        status = "Resigned" if rng.random() < 0.12 else "Active"
        rows.append({
            "Employee ID": f"EMP-{i:04d}",
            "Full Name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            "Gender": rng.choice(["Female", "Male"]),
            "Department": dept,
            "Job Title": TITLES[dept][level],
            "Branch": rng.choices(BRANCHES, weights=[45, 15, 13, 15, 12])[0],
            "Hire Date": hire.isoformat(),
            "Monthly Salary (ETB)": int(salary),
            "Performance Rating": rng.choices([1, 2, 3, 4, 5], weights=[3, 10, 45, 30, 12])[0],
            "Leave Days Taken": rng.randint(0, 24),
            "Status": status,
        })
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    active = sum(r["Status"] == "Active" for r in rows)
    print(f"wrote {OUT.name}: {len(rows)} employees, {active} active")


if __name__ == "__main__":
    main()
