"""Structured PostgreSQL expressions. No user-supplied SQL fragments."""
from dataclasses import dataclass
from core import Condition, TYPES, ident

COMPARE = ("=", "<>", ">", ">=", "<", "<=")
MODES = ("ANY", "ALL", "EXISTS", "NOT EXISTS", "IN", "NOT IN")


@dataclass
class Subquery:
    mode: str
    table: str
    selected: str = ""
    column: str = ""
    op: str = "="
    filters: tuple = ()
    correlation: tuple = ()  # inner column, comparison, outer column
    nested: tuple = ()
    is_subquery = True

    def validate_outer(self, columns):
        if self.mode not in ("EXISTS", "NOT EXISTS") and self.column not in columns:
            raise ValueError("Выбери сравниваемый столбец внешнего запроса.")
        if self.correlation and self.correlation[2] not in columns:
            raise ValueError("Нет внешнего столбца корреляции.")

    def sql(self, outer_alias="outer_row", depth=1):
        if self.mode not in MODES or self.op not in COMPARE:
            raise ValueError("Недопустимый оператор подзапроса.")
        alias = f"sub_{depth}"
        exists = self.mode in ("EXISTS", "NOT EXISTS")
        target = "1" if exists else f"{alias}.{ident(self.selected)}"
        query = f"SELECT {target} FROM {ident(self.table)} AS {alias}"
        parts, params = [], []
        for cond in self.filters:
            sql, values = cond.sql()
            parts.append(f"{alias}.{sql}")
            params.extend(values)
        if self.correlation:
            inner, op, outer = self.correlation
            if op not in COMPARE:
                raise ValueError("Недопустимое сравнение корреляции.")
            parts.append(f"{alias}.{ident(inner)} {op} {outer_alias}.{ident(outer)}")
        for nested in self.nested:
            sql, values = nested.sql(alias, depth + 1)
            parts.append(sql)
            params.extend(values)
        if parts:
            query += " WHERE " + " AND ".join(parts)
        if exists:
            return f"{self.mode} ({query})", params
        operator = self.mode if self.mode in ("IN", "NOT IN") else f"{self.op} {self.mode}"
        return f"{outer_alias}.{ident(self.column)} {operator} ({query})", params

    def label(self):
        return f"{self.mode}: {self.table}" + (" (коррелированный)" if self.correlation else "")


@dataclass
class CaseExpression:
    alias: str
    branches: tuple  # (Condition, result text or None)
    otherwise: str | None = None

    @property
    def columns(self):
        return tuple(c.column for c, _ in self.branches)

    def sql(self):
        if not self.branches:
            raise ValueError("Добавь хотя бы один WHEN.")
        parts, params = ["CASE"], []
        for condition, result in self.branches:
            clause, values = condition.sql()
            parts.append(f"WHEN {clause} THEN %s::text")
            params.extend(values)
            params.append(result)
        parts.append("ELSE %s::text END")
        params.append(self.otherwise)
        return " ".join(parts), params


@dataclass
class NullExpression:
    alias: str
    function: str
    column: str
    value: str | None

    @property
    def columns(self):
        return (self.column,)

    def sql(self):
        if self.function not in ("COALESCE", "NULLIF"):
            raise ValueError("Недопустимая функция NULL.")
        return f"{self.function}({ident(self.column)}, %s)", [self.value]


def literal(value):
    # DDL cannot bind a value in ENUM labels; use an explicit escaped literal.
    if '\x00' in value:
        raise ValueError("Нулевой символ недопустим.")
    return "E'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def type_sql(name, user_types=()):
    if name in TYPES:
        return name
    if name in user_types:
        return 'lab_sql.' + ident(name)
    raise ValueError("Выбери существующий тип из списка.")


def create_enum_sql(name, values):
    if not values or len(set(values)) != len(values):
        raise ValueError("Добавь уникальные значения ENUM.")
    if any(len(value.encode('utf-8')) > 63 for value in values):
        raise ValueError("Значение ENUM не должно превышать 63 байта.")
    return f"CREATE TYPE lab_sql.{ident(name)} AS ENUM ({', '.join(literal(v) for v in values)})"


def create_composite_sql(name, fields, user_types=()):
    if not fields or len({c for c, _ in fields}) != len(fields):
        raise ValueError("Добавь атрибуты с уникальными именами.")
    parts = [f"{ident(c)} {type_sql(t, user_types)}" for c, t in fields]
    return f"CREATE TYPE lab_sql.{ident(name)} AS ({', '.join(parts)})"


def create_table_sql(name, fields, user_types=()):
    """fields are (name, type, primary_key, not_null)."""
    if not fields or len({r[0] for r in fields}) != len(fields):
        raise ValueError("Добавь столбцы с уникальными именами.")
    parts = [f"{ident(c)} {type_sql(t, user_types)}" + (" NOT NULL" if nn else "")
             for c, t, pk, nn in fields]
    keys = [ident(c) for c, t, pk, nn in fields if pk]
    if keys:
        parts.append(f"PRIMARY KEY ({', '.join(keys)})")
    return f"CREATE TABLE lab_sql.{ident(name)} ({', '.join(parts)})"


def list_types(db):
    _, rows = db.run("""
        SELECT t.typname, CASE t.typtype WHEN 'e' THEN 'ENUM' ELSE 'COMPOSITE' END
        FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
        LEFT JOIN pg_class c ON c.oid=t.typrelid
        WHERE n.nspname='lab_sql' AND (t.typtype='e' OR (t.typtype='c' AND c.relkind='c'))
        ORDER BY t.typname
    """)
    return rows


def type_details(db, name, kind):
    if kind == "ENUM":
        _, rows = db.run("""SELECT e.enumlabel FROM pg_enum e JOIN pg_type t ON t.oid=e.enumtypid
            JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='lab_sql' AND t.typname=%s
            ORDER BY e.enumsortorder""", [name])
    else:
        _, rows = db.run("""SELECT a.attname, format_type(a.atttypid,a.atttypmod)
            FROM pg_attribute a JOIN pg_type t ON t.typrelid=a.attrelid
            JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='lab_sql' AND t.typname=%s
            AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum""", [name])
    return rows
