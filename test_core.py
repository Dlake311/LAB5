import unittest
from core import (ident, check_expression, Condition, Aggregate, select_sql,
                  table_source, join_source, string_sql)


class BuilderTests(unittest.TestCase):
    def test_ident(self):
        self.assertEqual(ident("имя"), '"имя"')
        for value in ('x"; DROP TABLE t', "a.b", "", "1abc", "x%y"):
            with self.assertRaises(ValueError):
                ident(value)

    def test_filter_parameters(self):
        sql, params = select_sql(table_source("people"), ["name"], ["name"],
                                 [Condition("name", "~*", "a.*")], order="name", descending=True)
        self.assertIn('"name" ~* %s', sql)
        self.assertTrue(sql.endswith('ORDER BY "name" DESC'))
        self.assertEqual(params, ["a.*"])

    def test_null(self):
        self.assertEqual(Condition("id", "IS NULL").sql(), ('"id" IS NULL', []))

    def test_group_having(self):
        avg = Aggregate("AVG", "salary", "mean")
        sql, params = select_sql('"employees"', ["dept", "salary"], ["dept"],
                                 groups=["dept"], aggregates=[avg], having=(avg, ">", "500"),
                                 order="mean")
        self.assertIn('AVG("salary") AS "mean"', sql)
        self.assertIn('GROUP BY "dept" HAVING AVG("salary") > %s', sql)
        self.assertEqual(params, ["500"])

    def test_invalid_group(self):
        with self.assertRaises(ValueError):
            select_sql('"t"', ["x", "y"], ["x"], aggregates=[Aggregate("COUNT", "*", "n")])

    def test_invalid_order(self):
        with self.assertRaises(ValueError):
            select_sql('"t"', ["x", "y"], ["x"], order="y")

    def test_join_variants(self):
        for kind in ("INNER", "LEFT", "RIGHT", "FULL"):
            sql, cols = join_source("a", "b", "id", "id", kind, ["id"], ["id"])
            self.assertIn(kind + " JOIN", sql)
            self.assertEqual(cols, ["a_id", "b_id"])

    def test_bad_join(self):
        with self.assertRaises(ValueError):
            join_source("a", "b", "missing", "id", "LEFT", ["id"], ["id"])

    def test_string_functions(self):
        for op in ("UPPER", "LOWER", "TRIM", "SUBSTRING", "LPAD", "RPAD", "CONCAT", "||"):
            sql, params = string_sql('"t"', "name", op, ["2", "3"])
            self.assertIn("SELECT", sql)
        sql, params = string_sql('"t"', "first", "CONCAT", ["", ""], "last")
        self.assertIn('CONCAT("first", "last")', sql)
        self.assertEqual(params, [])

    def test_invalid_lengths(self):
        with self.assertRaises(ValueError):
            string_sql('"t"', "name", "SUBSTRING", ["0", "3"])
        with self.assertRaises(ValueError):
            string_sql('"t"', "name", "LPAD", ["-1", "x"])

    def test_check_expression(self):
        self.assertEqual(check_expression("salary >= 0"), "salary >= 0")
        with self.assertRaises(ValueError):
            check_expression("true; DROP TABLE t")


if __name__ == "__main__":
    unittest.main()
