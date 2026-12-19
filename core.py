"""PostgreSQL SQL builders and transactional database access."""
import re
from dataclasses import dataclass

TYPES = ("text", "integer", "bigint", "numeric", "real", "boolean", "date", "timestamp", "varchar(100)")
OPS = ("=", "<>", ">", ">=", "<", "<=", "LIKE", "~", "~*", "!~", "!~*", "SIMILAR TO", "NOT SIMILAR TO", "IS NULL", "IS NOT NULL")
AGGS = ("COUNT", "AVG", "SUM", "MIN", "MAX")


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[^\W\d]\w{0,62}", value, re.UNICODE):
        raise ValueError("Имя должно начинаться с буквы или _, далее буквы, цифры и _. Максимум 63 символа.")
    if len(value.encode("utf-8")) > 63:
        raise ValueError("Имя превышает лимит PostgreSQL в 63 байта.")
    return '"' + value + '"'


def check_expression(value):
    if not value.strip() or any(x in value for x in (";", "--", "/*", "*/", "%")):
        raise ValueError("Введите одно выражение CHECK без ; и комментариев.")
    return value


def col_list(names):
    if not names:
        raise ValueError("Выберите хотя бы один столбец.")
    return ", ".join(ident(n) for n in names)


@dataclass
class Condition:
    column: str
    op: str
    value: str = ""

    def sql(self):
        if self.op not in OPS:
            raise ValueError("Неизвестный оператор.")
        if self.op in ("IS NULL", "IS NOT NULL"):
            return f"{ident(self.column)} {self.op}", []
        column = ident(self.column)
        if self.op in ("SIMILAR TO", "NOT SIMILAR TO"):
            column += "::text"
        return f"{column} {self.op} %s", [self.value]


@dataclass
class Aggregate:
    function: str
    column: str
    alias: str

    def sql(self):
        if self.function not in AGGS:
            raise ValueError("Неизвестная агрегатная функция.")
        if self.column == "*" and self.function != "COUNT":
            raise ValueError("Только COUNT поддерживает *.")
        target = "*" if self.column == "*" else ident(self.column)
        return f"{self.function}({target})"


def select_sql(source, columns, selected, conditions=(), groups=(), aggregates=(), having=None,
               order=None, descending=False, computed=(), grouping=None, result_conditions=()):
    """source is a trusted SQL fragment built by table_source/join_source."""
    grouping_clause = grouping.sql() if grouping else None
    if grouping:
        groups = grouping.columns
    for c in (*selected, *groups):
        if c not in columns:
            raise ValueError(f"Нет столбца {c}.")
    for condition in conditions:
        if getattr(condition, 'is_subquery', False):
            condition.validate_outer(columns)
        elif condition.column not in columns:
            raise ValueError(f"Нет столбца {condition.column}.")
    for a in aggregates:
        if a.column != "*" and a.column not in columns:
            raise ValueError("Нет столбца агрегирования.")
    if not selected and not aggregates and not computed:
        raise ValueError("Выберите столбцы или агрегат.")
    if (groups or aggregates or grouping) and any(c not in groups for c in selected):
        raise ValueError("Обычные столбцы SELECT должны входить в GROUP BY.")
    for expr in computed:
        if any(c not in columns for c in expr.columns):
            raise ValueError("Нет столбца вычисляемого выражения.")
        if (groups or aggregates or grouping) and any(c not in groups for c in expr.columns):
            raise ValueError("Столбцы вычисляемого выражения должны входить в GROUP BY.")
    aliases = [a.alias for a in aggregates] + [e.alias for e in computed]
    if grouping and grouping.mask and groups:
        aliases.append('grouping_mask')
    if len(set(aliases + list(selected))) != len(aliases + list(selected)):
        raise ValueError("Имена столбцов результата должны быть уникальными.")
    expressions = [ident(c) for c in selected]
    expressions += [f"{a.sql()} AS {ident(a.alias)}" for a in aggregates]
    if grouping and grouping.mask and groups:
        expressions.append(f'GROUPING({col_list(groups)}) AS "grouping_mask"')
    params = []
    for expr in computed:
        part, values = expr.sql()
        expressions.append(f"{part} AS {ident(expr.alias)}")
        params.extend(values)
    if any(getattr(c, 'is_subquery', False) for c in conditions):
        source = f"(SELECT * FROM {source}) AS outer_row"
    sql = "SELECT " + ", ".join(expressions) + " FROM " + source
    if conditions:
        parts = []
        for cond in conditions:
            part, values = cond.sql()
            parts.append(part)
            params.extend(values)
        sql += " WHERE " + " AND ".join(parts)
    if grouping_clause:
        sql += " GROUP BY " + grouping_clause
    elif groups:
        sql += " GROUP BY " + col_list(groups)
    if having:
        if not aggregates and not groups and not grouping:
            raise ValueError("HAVING требует группировки или агрегата.")
        a, op, value = having
        if a not in aggregates or op not in ("=", "<>", ">", ">=", "<", "<="):
            raise ValueError("Некорректный HAVING.")
        sql += f" HAVING {a.sql()} {op} %s"
        params.append(value)
    if result_conditions:
        # WHERE in the outer query filters already calculated window ranks/values.
        parts = []
        for cond in result_conditions:
            if not isinstance(cond, Condition) or cond.column not in list(selected) + aliases:
                raise ValueError("Фильтр результата требует выводимый столбец. Измени или очисти фильтры результата.")
            part, values = cond.sql()
            parts.append(part)
            params.extend(values)
        sql = "SELECT * FROM (" + sql + ") AS result_rows WHERE " + " AND ".join(parts)
    if order:
        if order not in list(selected) + aliases:
            raise ValueError("Сортировка доступна по выводимым столбцам.")
        sql += f" ORDER BY {ident(order)} {'DESC' if descending else 'ASC'}"
    return sql, params


def table_source(table):
    return ident(table)


def join_source(left, right, lc, rc, kind, left_cols, right_cols):
    if kind not in ("INNER", "LEFT", "RIGHT", "FULL"):
        raise ValueError("Неизвестный тип JOIN.")
    if lc not in left_cols or rc not in right_cols:
        raise ValueError("Выберите существующие поля соединения.")
    # Prefixes also support joining a table to itself. Short aliases fit PG's limit.
    names = [f"a_{c}" for c in left_cols] + [f"b_{c}" for c in right_cols]
    expressions = [f'a.{ident(c)} AS {ident("a_" + c)}' for c in left_cols]
    expressions += [f'b.{ident(c)} AS {ident("b_" + c)}' for c in right_cols]
    sql = (f"(SELECT {', '.join(expressions)} FROM {ident(left)} a {kind} JOIN "
           f"{ident(right)} b ON a.{ident(lc)} = b.{ident(rc)}) AS joined")
    return sql, names


def string_sql(source, column, operation, args, second_column=None):
    c = ident(column)
    if operation in ("UPPER", "LOWER", "TRIM"):
        expr, params = f"{operation}({c}::text)", []
    elif operation == "SUBSTRING":
        start, length = int(args[0]), int(args[1])
        if start < 1 or length < 0:
            raise ValueError("Начало ≥ 1, длина ≥ 0.")
        expr, params = f"SUBSTRING({c}::text FROM %s FOR %s)", [start, length]
    elif operation in ("LPAD", "RPAD"):
        length = int(args[0])
        if not 0 <= length <= 10000 or not args[1]:
            raise ValueError("Длина от 0 до 10000, символ заполнения обязателен.")
        expr, params = f"{operation}({c}::text, %s, %s)", [length, args[1]]
    elif operation == "CONCAT":
        expr, params = (f"CONCAT({c}, {ident(second_column)})", []) if second_column else (f"CONCAT({c}, %s::text)", [args[0]])
    elif operation == "||":
        expr, params = (f"{c}::text || {ident(second_column)}::text", []) if second_column else (f"{c}::text || %s", [args[0]])
    else:
        raise ValueError("Неизвестная строковая функция.")
    return f"SELECT {c}::text AS original, {expr} AS result FROM {source}", params


class Database:
    def __init__(self, dsn):
        self.dsn = dsn

    def run(self, statement, params=()):
        import psycopg
        # Connection context commits on success and rolls back on any exception.
        options = self.dsn if isinstance(self.dsn, dict) else {"conninfo": self.dsn}
        with psycopg.connect(**options, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL search_path TO lab_sql, pg_catalog")
                cur.execute(statement, params or None)
                if cur.description:
                    return [d.name for d in cur.description], cur.fetchall()
                return [], []

    def tables(self):
        _, rows = self.run("SELECT table_name FROM information_schema.tables WHERE table_schema='lab_sql' AND table_type='BASE TABLE' ORDER BY table_name")
        return [r[0] for r in rows]

    def columns(self, table):
        _, rows = self.run("SELECT column_name, CASE WHEN data_type='USER-DEFINED' THEN udt_name ELSE data_type END, is_nullable FROM information_schema.columns WHERE table_schema='lab_sql' AND table_name=%s ORDER BY ordinal_position", [table])
        return rows

    def constraints(self, table):
        _, rows = self.run("SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='lab_sql' AND t.relname=%s ORDER BY c.conname", [table])
        return rows
