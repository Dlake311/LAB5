import os
import unittest
from core import select_sql, Condition, Aggregate
from reports import Grouping, Source, Join, Query, Block, compile_cte, create_view_sql, view_action_sql, bind_definition


class ReportsTests(unittest.TestCase):
    def test_rollup_cube(self):
        for mode in ('ROLLUP','CUBE'):
            spec=Grouping(mode,('dept','year'),mask=True)
            sql,params=select_sql('"t"',['dept','year','salary'],['dept','year'],aggregates=[Aggregate('SUM','salary','total')],grouping=spec,order='grouping_mask')
            self.assertIn(f'GROUP BY {mode} ("dept", "year")',sql)
            self.assertIn('GROUPING("dept", "year") AS "grouping_mask"',sql)
            self.assertEqual(params,[])

    def test_grouping_sets(self):
        grouping=Grouping('GROUPING SETS',sets=(('dept','year'),('dept',),('year',),()))
        sql,_=select_sql('"t"',['dept','year'],['dept','year'],grouping=grouping)
        self.assertIn('GROUPING SETS (("dept", "year"), ("dept"), ("year"), ())',sql)
        sql,_=select_sql('"t"',['dept'],[],aggregates=[Aggregate('COUNT','*','n')],grouping=Grouping('GROUPING SETS',sets=((),)))
        self.assertIn('GROUPING SETS (())',sql)

    def test_invalid_groupings(self):
        for g in (Grouping('ROLLUP',()),Grouping('CUBE',('x','x')),Grouping('GROUPING SETS',sets=((),())),Grouping('bad')):
            with self.assertRaises(ValueError): g.sql()
        with self.assertRaises(ValueError): select_sql('"t"',['dept','salary'],['salary'],grouping=Grouping('ROLLUP',('dept',)))

    def test_view_and_materialized_ddl(self):
        query,params=select_sql('lab_sql."staff"',['name'],['name'],[Condition('name','LIKE',"O'Reilly%")])
        view=create_view_sql('v','VIEW',query,params)
        self.assertIn("WHERE \"name\" LIKE E'O''Reilly%'",view)
        self.assertTrue(view.startswith('CREATE VIEW lab_sql."v" AS SELECT'))
        self.assertTrue(create_view_sql('v','VIEW',query,params,True).startswith('CREATE OR REPLACE VIEW'))
        self.assertTrue(create_view_sql('mv','MATERIALIZED VIEW',query,params).startswith('CREATE MATERIALIZED VIEW'))
        self.assertEqual(view_action_sql('mv','MATERIALIZED VIEW','refresh'),'REFRESH MATERIALIZED VIEW lab_sql."mv"')
        self.assertEqual(view_action_sql('v','VIEW','rename','v2'),'ALTER VIEW lab_sql."v" RENAME TO "v2"')
        self.assertEqual(view_action_sql('v','VIEW','drop'),'DROP VIEW lab_sql."v" RESTRICT')
        with self.assertRaises(ValueError): view_action_sql('v','VIEW','refresh')
        with self.assertRaises(ValueError): create_view_sql('v','MATERIALIZED VIEW',query,params,True)

    def test_definition_parameters_safety(self):
        sql=bind_definition('SELECT %s::text, %s::text, %s::text',["x'; DROP TABLE t; --",'a\\b',None])
        self.assertEqual(sql,"SELECT E'x''; DROP TABLE t; --'::text, E'a\\\\b'::text, NULL::text")
        with self.assertRaises(ValueError): bind_definition('DELETE FROM t',[])
        with self.assertRaises(ValueError): bind_definition('SELECT %s',[])

    def test_cte_chain(self):
        staff=Source('staff',('id','dept','salary'))
        first=Block('filtered',Query(staff,('dept','salary'),(Condition('salary','>','50'),)))
        filtered=Source('filtered',('dept','salary'),True)
        second=Block('summary',Query(filtered,('dept',),groups=('dept',),aggregates=(Aggregate('AVG','salary','mean'),)))
        final=Query(Source('summary',('dept','mean'),True),('dept','mean'),(Condition('mean','>','80'),))
        sql,params=compile_cte([first,second],final)
        self.assertIn('WITH "filtered" AS (SELECT "dept", "salary" FROM lab_sql."staff"',sql)
        self.assertIn('"summary" AS (SELECT "dept", AVG("salary") AS "mean" FROM "filtered" GROUP BY "dept")',sql)
        self.assertTrue(sql.endswith('SELECT "dept", "mean" FROM "summary" WHERE "mean" > %s'))
        self.assertEqual(params,['50','80'])

    def test_cte_join(self):
        a=Block('a',Query(Source('t',('id',)),('id',)))
        b=Block('b',Query(Source('u',('id','name')),('id','name')))
        join=Join(Source('a',('id',),True),Source('b',('id','name'),True),'id','id','LEFT')
        sql,_=compile_cte([a,b],Query(join,('a_id','b_name')))
        self.assertIn('FROM "a" a LEFT JOIN "b" b ON a."id" = b."id"',sql)
        self.assertIn('SELECT "a_id", "b_name"',sql)

    def test_cte_invalid_dependency(self):
        a=Block('a',Query(Source('future',('id',),True),('id',)))
        final=Query(Source('a',('id',),True),('id',))
        with self.assertRaises(ValueError): compile_cte([a],final)
        good=Block('a',Query(Source('t',('id',)),('id',)))
        with self.assertRaises(ValueError): compile_cte([good,good],final)
        with self.assertRaises(ValueError): compile_cte([good],Query(Source('a',('wrong',),True),('wrong',)))


@unittest.skipUnless(os.environ.get('LAB_TEST_DSN'),'LAB_TEST_DSN не задан')
class ReportsPostgresTests(unittest.TestCase):
    def setUp(self):
        import psycopg,uuid
        self.conn=psycopg.connect(os.environ['LAB_TEST_DSN']); self.cur=self.conn.cursor()
        self.name='report_test_'+uuid.uuid4().hex[:10]
        self.cur.execute('CREATE SCHEMA IF NOT EXISTS lab_sql')
        self.cur.execute(f'CREATE TABLE lab_sql."{self.name}" (dept integer, yr integer, salary integer)')
        self.cur.execute(f'INSERT INTO lab_sql."{self.name}" VALUES (1,2025,10),(1,2026,20),(2,2025,30)')

    def tearDown(self): self.conn.rollback(); self.conn.close()

    def test_grouping_modes(self):
        for mode,count in (('ROLLUP',6),('CUBE',8),('GROUPING SETS',3)):
            g=Grouping(mode,('dept','yr'),(('dept',),()),True)
            sql,p=select_sql(f'lab_sql."{self.name}"',['dept','yr','salary'],['dept'] if mode=='GROUPING SETS' else ['dept','yr'],aggregates=[Aggregate('SUM','salary','total')],grouping=g)
            self.cur.execute(sql,p); rows=self.cur.fetchall(); self.assertEqual(len(rows),count); self.assertTrue(any(row[-2]==60 for row in rows))

    def test_view_refresh_and_cte(self):
        name=self.name; src=Source(name,('dept','yr','salary'))
        block=Block('filtered',Query(src,('dept','salary'),(Condition('salary','>','10'),)))
        final=Query(Source('filtered',('dept','salary'),True),('dept',),groups=('dept',),aggregates=(Aggregate('SUM','salary','total'),))
        sql,p=compile_cte([block],final)
        self.cur.execute(sql,p); self.assertEqual(sorted(self.cur.fetchall()),[(1,20),(2,30)])
        v=name+'_v'; m=name+'_m'
        self.cur.execute(create_view_sql(v,'VIEW',sql,p)); self.cur.execute(create_view_sql(m,'MATERIALIZED VIEW',sql,p))
        self.cur.execute(f'INSERT INTO lab_sql."{name}" VALUES (1,2026,40)')
        self.cur.execute(f'SELECT total FROM lab_sql."{v}" WHERE dept=1'); self.assertEqual(self.cur.fetchone()[0],60)
        self.cur.execute(f'SELECT total FROM lab_sql."{m}" WHERE dept=1'); self.assertEqual(self.cur.fetchone()[0],20)
        self.cur.execute(view_action_sql(m,'MATERIALIZED VIEW','refresh'))
        self.cur.execute(f'SELECT total FROM lab_sql."{m}" WHERE dept=1'); self.assertEqual(self.cur.fetchone()[0],60)


if __name__=='__main__': unittest.main()
