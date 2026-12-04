import uuid
from datetime import UTC, datetime, timedelta

from app.models import Dataset
from app.services.suggestions import suggest_for_dataset, suggest_questions


def dataset(name, columns, rows=100, uploaded_days_ago=0):
    return Dataset(id=uuid.uuid4(), name=name, table_name=name.lower(), schema_name="s",
                   source_filename=f"{name}.csv", row_count=rows, columns=columns,
                   created_at=datetime.now(UTC) - timedelta(days=uploaded_days_ago))


SALES = dataset("Sales", [
    {"name": "order_id", "original_name": "Order ID", "type": "text", "examples": ["ORD-1"]},
    {"name": "order_date", "original_name": "Order Date", "type": "date", "min": "2025-06-01", "max": "2026-11-27"},
    {"name": "branch", "original_name": "Branch", "type": "text", "values": ["Bole", "Piassa", "Hawassa"]},
    {"name": "product", "original_name": "Product", "type": "text", "values": [f"P{i}" for i in range(20)]},
    {"name": "category", "original_name": "Category", "type": "text", "values": ["Groceries", "Electronics"]},
    {"name": "quantity", "original_name": "Quantity", "type": "integer", "min": 1, "max": 10},
    {"name": "total_etb", "original_name": "Total (ETB)", "type": "number", "min": 85, "max": 37000},
], rows=11044, uploaded_days_ago=5)

EMPLOYEES = dataset("Employees", [
    {"name": "employee_id", "original_name": "Employee ID", "type": "text", "examples": ["EMP-0001"]},
    {"name": "gender", "original_name": "Gender", "type": "text", "values": ["Female", "Male"]},
    {"name": "department", "original_name": "Department", "type": "text", "values": ["IT", "Sales", "Finance"]},
    {"name": "hire_date", "original_name": "Hire Date", "type": "date", "min": "2016-01-02", "max": "2025-11-30"},
    {"name": "monthly_salary_etb", "original_name": "Monthly Salary (ETB)", "type": "integer", "min": 12000, "max": 90000},
    {"name": "performance_rating", "original_name": "Performance Rating", "type": "integer", "min": 1, "max": 5},
    {"name": "status", "original_name": "Status", "type": "text", "values": ["Active", "Resigned"]},
], rows=250)


def test_sales_suggestions_use_real_columns_values_and_last_full_month():
    questions = suggest_for_dataset(SALES)
    assert "Which branch had the highest total in October 2026?" in questions  # data ends Nov 27 -> Oct
    assert "What was the total per month in 2026?" in questions
    assert "What are the top 5 products by quantity?" in questions
    assert "Compare the total for Bole in September 2026 and October 2026" in questions


def test_hr_suggestions_use_averages_status_and_no_month_filter():
    questions = suggest_for_dataset(EMPLOYEES)
    assert "Which department had the highest average monthly salary?" in questions  # department before gender
    assert "How many employees are Active?" in questions  # noun from employee_id
    assert "What percentage of employees are Resigned?" in questions
    assert not any(" in November 2025" in q for q in questions)  # salary isn't filtered by hire month


def test_ids_are_never_used_as_measures_or_groups():
    joined = " ".join(suggest_for_dataset(SALES) + suggest_for_dataset(EMPLOYEES))
    assert "order id" not in joined and "employee id" not in joined


def test_mixed_datasets_newest_first_at_most_six():
    result = suggest_questions([SALES, EMPLOYEES])  # Employees uploaded after Sales
    assert len(result) <= 6
    assert result[0].dataset == "Employees"  # the newest upload leads
    assert {s.dataset for s in result} == {"Sales", "Employees"}  # both are represented
    assert all(s.dataset_id in (SALES.id, EMPLOYEES.id) for s in result)


def test_second_file_with_same_columns_gets_its_own_suggestions():
    # The bug report: a new sales file with the same columns produced the SAME question text,
    # which was de-duplicated away, so the new file never appeared.
    new_sales = dataset("New Sales", SALES.columns, rows=1500, uploaded_days_ago=0)
    result = suggest_questions([SALES, new_sales])
    assert result[0].dataset == "New Sales"
    shared = "What was the total per month in 2026?"
    assert {s.dataset_id for s in result if s.question == shared} == {SALES.id, new_sales.id}


def test_single_dataset_is_not_limited_to_its_share():
    # Alone, a dataset gets every suggestion it has (up to 6), not just the 3-per-dataset share.
    expected = min(6, len(suggest_for_dataset(EMPLOYEES)))
    assert expected > 3
    assert len(suggest_questions([EMPLOYEES])) == expected


def test_no_datasets_means_no_suggestions():
    assert suggest_questions([]) == []


PRODUCTS = dataset("products", [
    {"name": "product", "original_name": "Product", "type": "text", "values": [f"P{i}" for i in range(20)]},
    {"name": "category", "original_name": "Category", "type": "text", "values": ["Groceries", "Electronics", "Household"]},
    {"name": "list_price_etb", "original_name": "List Price (ETB)", "type": "integer", "min": 85, "max": 18500},
    {"name": "launched_on", "original_name": "Launched On", "type": "date", "min": "2023-01-03", "max": "2025-04-24"},
], rows=20)


def test_catalog_uses_its_own_name_not_vague_records():
    questions = suggest_for_dataset(PRODUCTS)
    assert "How many products per year by launched on?" in questions
    assert not any("records" in q for q in questions)


def test_no_pointless_average_when_each_row_is_unique():
    questions = suggest_for_dataset(PRODUCTS)
    assert "Which product had the highest list price?" in questions  # not "average list price"
    assert "Show the average list price by category" in questions  # categories group many products
