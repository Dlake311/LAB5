import os
import unittest
from core import Condition, Aggregate, select_sql
from advanced import (Subquery, CaseExpression, NullExpression, create_enum_sql,
                      create_composite_sql, create_table_sql, type_sql, literal)


class AdvancedBuilders(unittest.TestCase):
    def test_similar_and_not(self):
        for operator in ("SIMILAR TO", "NOT SIMILAR TO"):
            sql, params = Condition("name", operator, "(A|B)%").sql()
            self.assertEqual(sql, f'"name"::text {operator} %s')
            self.assertEqual(params, ["(A|B)%"])

    def test_any_all(self):
        for mode in ("ANY", "ALL", "IN", "NOT IN"):
            sub = Subquery(mode, "other", "salary", "salary", ">", (Condition("id", ">", "2"),))
            sql, params = select_sql('"employees"', ["salary"], ["salary"], [sub])
            self.assertIn('FROM (SELECT * FROM "employees") AS outer_row', sql)
            self.assertIn(f'{mode} (SELECT sub_1."salary" FROM "other" AS sub_1', sql)
            self.assertEqual(params, ["2"])

    def test_exists_correlation_and_nested(self):
        inner = Subquery("EXISTS", "employees", correlation=("department_id", "=", "id"), filters=(Condition("salary", ">", "10"),))
        outer = Subquery("EXISTS", "departments", correlation=("id", "=", "department_id"), nested=(inner,))
        sql, params = select_sql('"employees"', ["id", "department_id"], ["id"], [outer])
        self.assertIn('sub_1."id" = outer_row."department_id"', sql)
        self.assertIn('sub_2."department_id" = sub_1."id"', sql)
        self.assertIn('EXISTS (SELECT 1', sql)
        self.assertEqual(params, ["10"])

    def test_invalid_subquery(self):
        for sub in (Subquery("ANY", "t", "id", "not_found"), Subquery("EXISTS", "t", correlation=("id", "=", "missing")), Subquery("EXISTS", "bad;table")):
            with self.assertRaises(ValueError):
                select_sql('"t"', ["id"], ["id"], [sub])

    def test_case_null_and_parameter_order(self):
        exprs = [CaseExpression("category", ((Condition("salary", ">", "100"), "high"), (Condition("salary", "IS NULL"), None)), "low"),
                 NullExpression("fixed", "COALESCE", "salary", "0"), NullExpression("missing", "NULLIF", "salary", "0")]
        sql, params = select_sql('"employees"', ["salary"], [], [Condition("salary", ">", "5")], computed=exprs, order="category")
        self.assertIn('CASE WHEN "salary" > %s THEN %s::text WHEN "salary" IS NULL THEN %s::text ELSE %s::text END AS "category"', sql)
        self.assertIn('COALESCE("salary", %s) AS "fixed"', sql)
        self.assertIn('NULLIF("salary", %s) AS "missing"', sql)
        self.assertEqual(params, ["100", "high", None, "low", "0", "0", "5"])

    def test_computed_group_validation(self):
        expr = NullExpression("fixed", "COALESCE", "salary", "0")
        agg = Aggregate("COUNT", "*", "n")
        with self.assertRaises(ValueError):
            select_sql('"t"', ["salary"], [], aggregates=[agg], computed=[expr])
        sql, _ = select_sql('"t"', ["salary"], [], groups=["salary"], aggregates=[agg], computed=[expr])
        self.assertIn('GROUP BY "salary"', sql)

    def test_multiple_aggregates(self):
        aggs = [Aggregate(fn, "salary", fn.lower()) for fn in ("COUNT", "SUM", "AVG", "MIN", "MAX")]
        sql, params = select_sql('"t"', ["dept", "salary"], ["dept"], groups=["dept"], aggregates=aggs, having=(aggs[0], ">", "1"))
        for agg in aggs:
            self.assertIn(f'{agg.function}("salary")', sql)
        self.assertIn('GROUP BY "dept" HAVING COUNT("salary") > %s', sql)
        self.assertEqual(params, ["1"])

    def test_types(self):
        self.assertEqual(create_enum_sql("state", ["new", "it's done"]), "CREATE TYPE lab_sql.\"state\" AS ENUM (E'new', E'it''s done')")
        self.assertEqual(literal("a\\b"), "E'a\\\\b'")
        self.assertEqual(create_composite_sql("address", [("city", "text"), ("state", "state")], ["state"]), 'CREATE TYPE lab_sql."address" AS ("city" text, "state" lab_sql."state")')
        sql = create_table_sql("orders", [("id", "integer", True, False), ("state", "state", False, True), ("addr", "address", False, False)], ["state", "address"])
        self.assertIn('"state" lab_sql."state" NOT NULL', sql)
        self.assertIn('"addr" lab_sql."address"', sql)
        self.assertIn('PRIMARY KEY ("id")', sql)
        for bad in ("unknown", "text; DROP TABLE t"):
            with self.assertRaises(ValueError):
                type_sql(bad, ["state"])
        with self.assertRaises(ValueError):
            create_enum_sql("state", ["a", "a"])


@unittest.skipUnless(os.environ.get("LAB_TEST_DSN"), "LAB_TEST_DSN не задан")
class AdvancedPostgres(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.conn = psycopg.connect(os.environ["LAB_TEST_DSN"])
        self.cur = self.conn.cursor()
        self.cur.execute("CREATE TEMP TABLE teams (id integer PRIMARY KEY)")
        self.cur.execute("CREATE TEMP TABLE staff (id integer, team integer, name text, salary integer)")
        self.cur.execute("INSERT INTO teams VALUES (1), (2), (3)")
        self.cur.execute("INSERT INTO staff VALUES (1,1,'Anna',100),(2,1,'Bob',80),(3,2,'Alex',NULL)")

    def tearDown(self):
        self.conn.rollback()
        self.conn.close()

    def run_query(self, *args, **kwargs):
        sql, params = select_sql(*args, **kwargs)
        self.cur.execute(sql, params)
        return self.cur.fetchall()

    def test_correlated_exists(self):
        sub = Subquery("EXISTS", "staff", filters=(Condition("salary", ">", "90"),), correlation=("team", "=", "id"))
        self.assertEqual(self.run_query('"teams"', ["id"], ["id"], [sub]), [(1,)])

    def test_any_all(self):
        fields = ["id", "team", "name", "salary"]
        for mode, expected in (("ANY", [(1,)]), ("ALL", [(1,)])):
            sub = Subquery(mode, "staff", "salary", "salary", ">", (Condition("salary", "=", "80"),))
            self.assertEqual(self.run_query('"staff"', fields, ["id"], [sub]), expected)

    def test_regex_case_null(self):
        exprs = [CaseExpression("category", ((Condition("salary", ">=", "100"), "high"),), "other"), NullExpression("fixed", "COALESCE", "salary", "0"), NullExpression("zero", "NULLIF", "salary", "100")]
        fields = ["id", "team", "name", "salary"]
        result = self.run_query('"staff"', fields, ["id"], [Condition("name", "SIMILAR TO", "A%")], computed=exprs, order="id")
        self.assertEqual(result, [(1,"high",100,None),(3,"other",0,None)])
        self.assertEqual(self.run_query('"staff"', fields, ["id"], [Condition("name", "NOT SIMILAR TO", "A%")]), [(2,)])

    def test_user_types(self):
        import uuid
        name = "test_" + uuid.uuid4().hex[:12]
        comp = name + "_composite"
        tbl = name + "_table"
        self.cur.execute("CREATE SCHEMA IF NOT EXISTS lab_sql")
        self.cur.execute(create_enum_sql(name, ["ready", "done"]))
        self.cur.execute(create_composite_sql(comp, [("city", "text"), ("status", name)], [name]))
        self.cur.execute(create_table_sql(tbl, [("id", "integer", True, False), ("status", name, False, False), ("info", comp, False, False)], [name, comp]))
        self.cur.execute(f'INSERT INTO lab_sql."{tbl}" VALUES (1, %s, ROW(%s, %s)::lab_sql."{comp}")', ["ready", "Paris", "done"])
        self.cur.execute(f'SELECT status::text, (info).city FROM lab_sql."{tbl}"')
        self.assertEqual(self.cur.fetchall(), [("ready", "Paris")])


if __name__ == "__main__":
    unittest.main()
