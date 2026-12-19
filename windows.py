"""Structured PostgreSQL window expressions (no user-supplied SQL)."""
from dataclasses import dataclass
from core import ident, col_list


@dataclass(frozen=True)
class WindowExpression:
    alias: str
    function: str
    partition: tuple = ()
    order: tuple = ()
    column: str = ""
    offset: int = 1

    @property
    def columns(self):
        return tuple(dict.fromkeys((*self.partition, *(c for c, _ in self.order),
                                    *((self.column,) if self.function in ("LAG", "LEAD") else ()))))

    def sql(self):
        ident(self.alias)
        if self.function not in ("RANK", "LAG", "LEAD"):
            raise ValueError("Неизвестная оконная функция.")
        if not self.order:
            raise ValueError("Добавь хотя бы один столбец ORDER BY.")
        if len(set(self.partition)) != len(self.partition) or len({c for c, _ in self.order}) != len(self.order):
            raise ValueError("Столбцы каждого списка должны быть уникальны.")
        if any(direction not in ("ASC", "DESC") for _, direction in self.order):
            raise ValueError("Выбери ASC или DESC.")
        if self.function == "RANK":
            expression, params = "RANK()", []
        else:
            if type(self.offset) is not int or not 0 <= self.offset <= 2147483647:
                raise ValueError("Смещение — целое число от 0 до 2147483647.")
            # A validated integer needs no SQL parameter.
            expression, params = f"{self.function}({ident(self.column)}, {self.offset})", []
        clauses = []
        if self.partition:
            clauses.append("PARTITION BY " + col_list(self.partition))
        clauses.append("ORDER BY " + ", ".join(f"{ident(c)} {d}" for c, d in self.order))
        return expression + " OVER (" + " ".join(clauses) + ")", params
