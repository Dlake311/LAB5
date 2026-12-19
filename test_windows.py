import os
import unittest
from core import Condition, Aggregate, select_sql
from windows import WindowExpression


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.cols = ["id", "department_id", "salary"]
        self.rank = WindowExpression("row_rank", "RANK", ("department_id",), (("salary", "DESC"),))

    def test_rank(self):
        sql, params = self.rank.sql()
        self.assertEqual(sql, 'RANK() OVER (PARTITION BY "department_id" ORDER BY "salary" DESC)')
        self.assertEqual(params, [])

    def test_multiple_sort_columns(self):
        expr = WindowExpression("r", "RANK", (), (("salary", "DESC"), ("id", "ASC")))
        self.assertEqual(expr.sql()[0], 'RANK() OVER (ORDER BY "salary" DESC, "id" ASC)')
        self.assertEqual(expr.columns, ("salary", "id"))

    def test_lag_and_lead(self):
        for fn, alias, offset in (("LAG", "previous", 2), ("LEAD", "following", 3)):
            expr = WindowExpression(alias, fn, ("department_id",), (("id", "ASC"),), "salary", offset)
            self.assertEqual(expr.sql()[0], f'{fn}("salary", {offset}) OVER (PARTITION BY "department_id" ORDER BY "id" ASC)')
            self.assertEqual(expr.columns, ("department_id", "id", "salary"))

    def test_offsets(self):
        for offset in (-1, 2147483648, "1; DROP TABLE t", 1.5, True):
            with self.assertRaises(ValueError):
                WindowExpression("prev", "LAG", (), (("id","ASC"),), "salary", offset).sql()
        self.assertIn('LAG("salary", 0)', WindowExpression("p", "LAG", (), (("id","ASC"),), "salary", 0).sql()[0])

    def test_invalid_specs(self):
        for expr in (WindowExpression("r", "SUM", (), (("id","ASC"),)),
                     WindowExpression("r", "RANK"),
                     WindowExpression("r", "RANK", (), (("id","ASC; DROP"),)),
                     WindowExpression("r", "RANK", (), (("id","ASC"),("id","DESC"))),
                     WindowExpression("r", "RANK", ("id","id"), (("id","ASC"),))):
            with self.assertRaises(ValueError):
                expr.sql()

    def test_post_filter_and_order(self):
        sql, params = select_sql('"employees"', self.cols, self.cols,
                                conditions=[Condition("salary", ">", "60000")],
                                computed=[self.rank], order="row_rank",
                                result_conditions=[Condition("row_rank", "<=", "2"), Condition("department_id","IS NOT NULL")])
        self.assertEqual(sql, 'SELECT * FROM (SELECT "id", "department_id", "salary", RANK() OVER (PARTITION BY "department_id" ORDER BY "salary" DESC) AS "row_rank" FROM "employees" WHERE "salary" > %s) AS result_rows WHERE "row_rank" <= %s AND "department_id" IS NOT NULL ORDER BY "row_rank" ASC')
        self.assertEqual(params, ["60000", "2"])

    def test_validation(self):
        with self.assertRaises(ValueError):
            select_sql('"t"', self.cols, ["id"], computed=[WindowExpression("x","LEAD",(),(("id","ASC"),),"missing")])
        with self.assertRaises(ValueError):
            select_sql('"t"', self.cols, ["id"], computed=[self.rank], result_conditions=[Condition("salary",">","1")])
        with self.assertRaises(ValueError):
            select_sql('"t"', self.cols, self.cols, computed=[WindowExpression("id","RANK",(),(("id","ASC"),))])

    def test_grouped_window(self):
        sql, _ = select_sql('"t"', self.cols, ["department_id"], groups=["department_id"],
                             aggregates=[Aggregate("SUM","salary","total")],
                             computed=[WindowExpression("r","RANK",(),(("department_id","ASC"),))])
        self.assertIn('GROUP BY "department_id"', sql)
        self.assertIn('RANK() OVER (ORDER BY "department_id" ASC)', sql)


@unittest.skipUnless(os.environ.get("LAB_TEST_DSN"), "LAB_TEST_DSN not set")
class WindowPostgresTests(unittest.TestCase):
    def test_window_values_and_post_filter(self):
        import psycopg
        with psycopg.connect(os.environ["LAB_TEST_DSN"]) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE TEMP TABLE window_test (id integer, dept integer, salary integer) ON COMMIT DROP")
                cur.execute("INSERT INTO window_test VALUES (1,1,100),(2,1,100),(3,1,70),(4,2,20),(5,2,10)")
                partition = ("dept",)
                order = (("salary","DESC"),("id","ASC"))
                expr = [WindowExpression("r","RANK",partition,(("salary","DESC"),)),
                        WindowExpression("p","LAG",partition,order,"salary",1),
                        WindowExpression("n","LEAD",partition,order,"salary",2)]
                cols = ["id","dept","salary"]
                sql, p = select_sql("window_test",cols,["id"],computed=expr,order="id")
                cur.execute(sql,p)
                self.assertEqual(cur.fetchall(), [(1,1,None,70),(2,1,100,None),(3,3,100,None),(4,1,None,None),(5,2,20,None)])
                sql,p = select_sql("window_test",cols,["id"],computed=expr,order="id",
                                   result_conditions=[Condition("r",">","1")])
                cur.execute(sql,p)
                self.assertEqual(cur.fetchall(),[(3,3,100,None),(5,2,20,None)])


if __name__ == "__main__":
    unittest.main()
