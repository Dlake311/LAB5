"""Optional integration tests. Set LAB_TEST_DSN to a disposable PostgreSQL database."""
import os
import unittest
from core import Database


@unittest.skipUnless(os.environ.get("LAB_TEST_DSN"), "LAB_TEST_DSN не задан")
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.environ["LAB_TEST_DSN"])
        # Temporary tables live only for one connection, so use a single transaction here.
        import psycopg
        self.conn = psycopg.connect(os.environ["LAB_TEST_DSN"])
        self.cur = self.conn.cursor()
        self.cur.execute("CREATE TEMP TABLE lab_test (id integer PRIMARY KEY, name text NOT NULL)")

    def tearDown(self):
        self.conn.rollback()
        self.conn.close()

    def test_alter_and_regex(self):
        self.cur.execute("ALTER TABLE lab_test ADD COLUMN salary numeric CHECK (salary >= 0)")
        self.cur.execute("INSERT INTO lab_test VALUES (1, 'Anna', 10), (2, 'Bob', 20)")
        self.cur.execute("SELECT name FROM lab_test WHERE name ~* %s", ["^anna$"])
        self.assertEqual(self.cur.fetchall(), [("Anna",)])

    def test_transaction_rollback(self):
        self.cur.execute("SAVEPOINT before_alter")
        self.cur.execute("ALTER TABLE lab_test ADD COLUMN extra text")
        import psycopg
        with self.assertRaises(psycopg.Error):
            self.cur.execute("ALTER TABLE lab_test ADD COLUMN extra text")
        self.cur.execute("ROLLBACK TO SAVEPOINT before_alter")
        self.cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='lab_test' AND column_name='extra'")
        self.assertEqual(self.cur.fetchall(), [])
