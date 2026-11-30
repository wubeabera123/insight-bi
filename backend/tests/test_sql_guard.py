import pytest

from app.ai.sql_guard import UnsafeSQLError, extract_sql, validate_sql

TABLES = {"sales", "products"}


def ok(sql: str, max_rows: int = 1000) -> str:
    return validate_sql(sql, TABLES, max_rows)


def rejected(sql: str) -> str:
    with pytest.raises(UnsafeSQLError) as info:
        validate_sql(sql, TABLES, 1000)
    return str(info.value)


# ---------- extract_sql ----------

def test_extracts_sql_from_markdown_fence():
    text = "Here you go:\n```sql\nSELECT 1;\n```\nHope it helps"
    assert extract_sql(text) == "SELECT 1"


def test_extract_without_fence_uses_whole_text():
    assert extract_sql("  SELECT branch FROM sales;  ") == "SELECT branch FROM sales"


# ---------- allowed queries ----------

def test_simple_select_gets_limit_added():
    assert ok("SELECT branch FROM sales").endswith("LIMIT 1000")


def test_existing_small_limit_is_kept():
    assert ok("SELECT branch FROM sales LIMIT 5").endswith("LIMIT 5")


def test_huge_limit_is_capped():
    assert ok("SELECT branch FROM sales LIMIT 999999").endswith("LIMIT 1000")


def test_aggregation_join_and_cte_are_allowed():
    sql = """
        WITH monthly AS (
            SELECT date_trunc('month', order_date) AS m, SUM(total_etb) AS revenue
            FROM sales GROUP BY 1
        )
        SELECT m, revenue FROM monthly ORDER BY m
    """
    assert "monthly" in ok(sql)


def test_join_between_allowed_tables():
    ok("SELECT s.product, p.supplier FROM sales s JOIN products p ON p.product = s.product")


def test_union_is_allowed():
    ok("SELECT product FROM sales UNION SELECT product FROM products")


def test_like_with_percent_is_allowed():
    ok("SELECT * FROM sales WHERE branch ILIKE '%bole%'")


# ---------- blocked: writes / DDL / multiple statements ----------

@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM sales",
        "UPDATE sales SET total_etb = 0",
        "INSERT INTO sales (branch) VALUES ('x')",
        "DROP TABLE sales",
        "TRUNCATE sales",
        "ALTER TABLE sales ADD COLUMN x int",
        "CREATE TABLE evil (id int)",
        "GRANT SELECT ON sales TO public",
    ],
)
def test_write_and_ddl_statements_are_rejected(sql):
    rejected(sql)


def test_multiple_statements_are_rejected():
    assert "one SQL statement" in rejected("SELECT 1 FROM sales; DROP TABLE sales")


def test_select_into_is_rejected():
    rejected("SELECT * INTO copy_of_sales FROM sales")


def test_data_modifying_cte_is_rejected():
    rejected("WITH d AS (DELETE FROM sales RETURNING *) SELECT * FROM d")


# ---------- blocked: other tables / schemas / system functions ----------

def test_unknown_table_is_rejected():
    assert "Unknown table" in rejected("SELECT * FROM users")


def test_schema_qualified_table_is_rejected():
    rejected("SELECT * FROM public.users")


def test_other_org_schema_is_rejected():
    rejected("SELECT * FROM org_deadbeef.sales")


def test_system_catalog_is_rejected():
    rejected("SELECT * FROM pg_catalog.pg_roles")


def test_information_schema_is_rejected():
    rejected("SELECT table_name FROM information_schema.tables")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(60)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT current_setting('is_superuser')",
        "SELECT set_config('role', 'postgres', false)",
        "SELECT version()",
    ],
)
def test_dangerous_functions_are_rejected(sql):
    rejected(sql)


def test_garbage_is_rejected():
    rejected("I could not write a query for that")


def test_empty_is_rejected():
    rejected("")
