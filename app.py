import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

from core import (Database, TYPES, OPS, AGGS, Condition, Aggregate, ident, col_list,
                  check_expression, table_source, join_source, select_sql, string_sql)
from advanced import type_sql
from advanced_gui import AdvancedGUI
from tcl_setup import configure_tcl
from reports_gui import ReportsGUI
from windows_gui import WindowsGUI


def combo(parent, values=(), initial="", width=22, readonly=True):
    var = tk.StringVar(value=initial)
    box = ttk.Combobox(parent, textvariable=var, values=list(values), width=width,
                       state="readonly" if readonly else "normal")
    return var, box


def table_view(parent):
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, show="headings", selectmode="browse")
    y = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    x = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
    tree.grid(row=0, column=0, sticky="nsew")
    y.grid(row=0, column=1, sticky="ns")
    x.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    tree._sort_state = {}
    def populate(names, rows):
        tree.delete(*tree.get_children())
        ids = [str(i) for i in range(len(names))]
        tree.configure(columns=ids)
        tree._sort_state.clear()
        for i, (key, name) in enumerate(zip(ids, names)):
            tree.heading(key, text=name, command=lambda k=key: sort(k))
            tree.column(key, width=max(100, min(220, len(name)*11+24)), stretch=True)
        for row in rows:
            tree.insert("", "end", values=["NULL" if v is None else str(v) for v in row])
    def sort(key):
        reverse = tree._sort_state.get(key, False)
        items = [(tree.set(item, key), item) for item in tree.get_children()]
        def sortkey(pair):
            try:
                return (0, float(pair[0]))
            except ValueError:
                return (1, pair[0].casefold())
        for index, (_, item) in enumerate(sorted(items, key=sortkey, reverse=reverse)):
            tree.move(item, "", index)
        tree._sort_state[key] = not reverse
    return frame, tree, populate


class App(WindowsGUI, ReportsGUI, AdvancedGUI, tk.Tk):
    _table_view = staticmethod(table_view)

    def __init__(self):
        configure_tcl()
        super().__init__()
        self.title("Лабораторная № 5 — PostgreSQL")
        self.geometry("1180x780")
        self.minsize(920, 640)
        self.db = None
        self.tables = []
        self.source = None
        self.columns = []
        self.conditions = []
        self.aggregates = []
        self.computed = []
        self.output_conditions = []
        self.output_filter_label = tk.StringVar(value="После SELECT: нет фильтров")
        self.grouping = None
        self.status = tk.StringVar(value="Подключись к PostgreSQL")
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Конструктор PostgreSQL", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="Подключение", command=self.connect_dialog).pack(side="right", padx=4)
        ttk.Button(top, text="Демо-таблицы", command=lambda: self.safe(self.demo)).pack(side="right", padx=4)
        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True, padx=10)
        self.data = ttk.Frame(self.book, padding=8)
        self.schema = ttk.Frame(self.book, padding=10)
        self.joins = ttk.Frame(self.book, padding=10)
        self.types = ttk.Frame(self.book, padding=10)
        self.views = ttk.Frame(self.book, padding=10)
        self.cte = ttk.Frame(self.book, padding=10)
        for frame, title in ((self.data, "Выборка данных"), (self.schema, "Структура / ALTER"), (self.joins, "Мастер JOIN"), (self.types, "Пользовательские типы"), (self.views,"Представления"), (self.cte,"Конструктор CTE")):
            self.book.add(frame, text=title)
        self.build_data()
        self.build_schema()
        self.build_joins()
        self.build_types()
        self.build_views()
        self.build_cte()
        ttk.Label(self, textvariable=self.status, padding=8).pack(fill="x")

    def safe(self, fn):
        try:
            return fn()
        except Exception as exc:
            self.status.set("Операция не выполнена")
            messagebox.showerror("Ошибка", str(exc), parent=self)

    def require(self):
        if not self.db:
            raise ValueError("Сначала подключись к PostgreSQL.")

    def connect_dialog(self):
        fields = [("host", "Хост", "localhost"), ("port", "Порт", "5432"),
                  ("dbname", "База", "postgres"), ("user", "Пользователь", "postgres"),
                  ("password", "Пароль", "")]
        def submit(values):
            db = Database(values)
            db.run("SELECT 1")
            db.run("CREATE SCHEMA IF NOT EXISTS lab_sql")
            self.db = db
            self.clear_cte()
            self.refresh()
            self.status.set("Подключено к PostgreSQL")
        self.form("Подключение", fields, submit)

    def form(self, title, fields, submit, parent=None):
        parent = parent or self
        win = tk.Toplevel(parent)
        win.title(title)
        win.transient(parent)
        win.grab_set()
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        variables = {}
        for row, (key, label, default) in enumerate(fields):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", padx=4, pady=5)
            if isinstance(default, (tuple, list)):
                var, widget = combo(body, default, default[0] if default else "", 30)
            else:
                var = tk.StringVar(value=default)
                widget = ttk.Entry(body, textvariable=var, width=34, show="*" if key == "password" else "")
            variables[key] = var
            widget.grid(row=row, column=1, sticky="ew", padx=4, pady=5)
        def apply():
            try:
                submit({k: v.get() for k, v in variables.items()})
            except Exception as exc:
                messagebox.showerror("Ошибка", str(exc), parent=win)
                return
            win.destroy()
        ttk.Button(body, text="Выполнить", command=apply).grid(row=len(fields), column=1, sticky="e", pady=8)
        win.bind("<Return>", lambda e: apply())
        return win

    def demo(self):
        self.require()
        self.db.run(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        self.refresh()
        self.status.set("Демо-таблицы готовы")

    def refresh(self):
        self.require()
        self.tables = self.db.tables()
        for box, var in ((self.table_box, self.table_var), (self.schema_box, self.schema_var),
                         (self.left_box, self.left_var), (self.right_box, self.right_var)):
            box.configure(values=self.tables)
            if var.get() not in self.tables:
                var.set(self.tables[0] if self.tables else "")
        self.source = None
        if self.table_var.get():
            self.set_table()
            self.preview()
        else:
            self.columns = []
            self.fill_lists()
        self.refresh_schema()
        self.refresh_join()
        self.refresh_types()
        self.refresh_views()

    def build_data(self):
        top = ttk.Frame(self.data)
        top.pack(fill="x", pady=4)
        ttk.Label(top, text="Таблица").pack(side="left")
        self.table_var, self.table_box = combo(top)
        self.table_box.pack(side="left", padx=6)
        self.table_box.bind("<<ComboboxSelected>>", lambda e: self.safe(self.set_table))
        ttk.Button(top, text="Записи", command=lambda: self.safe(self.records)).pack(side="left", padx=4)
        ttk.Button(top, text="Отдельное окно вывода", command=lambda: self.safe(self.open_results)).pack(side="left", padx=4)
        ttk.Button(top, text="Строковые функции", command=lambda: self.safe(self.strings)).pack(side="right")
        ttk.Button(top, text="RANK / LAG / LEAD", command=lambda: self.safe(self.window_dialog)).pack(side="left", padx=4)
        self.source_label = tk.StringVar(value="Источник не выбран")
        ttk.Label(self.data, textvariable=self.source_label).pack(anchor="w")
        split = ttk.Panedwindow(self.data, orient="horizontal")
        split.pack(fill="both", expand=True, pady=5)
        scroll = ttk.Frame(split)
        canvas = tk.Canvas(scroll, width=285, highlightthickness=0)
        scrollbar = ttk.Scrollbar(scroll, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        controls = ttk.Frame(canvas, padding=6)
        canvas_item = canvas.create_window((0, 0), window=controls, anchor="nw")
        controls.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(canvas_item, width=e.width))
        def wheel(event):
            canvas.yview_scroll(-int(event.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        results = ttk.Frame(split, padding=6)
        split.add(scroll, weight=1)
        split.add(results, weight=3)
        def list_section(title, height):
            ttk.Label(controls, text=title).pack(anchor="w", pady=(5, 1))
            box = tk.Listbox(controls, height=height, selectmode="multiple", exportselection=False)
            box.pack(fill="x")
            return box
        self.selected = list_section("Столбцы SELECT", 5)
        self.selected.bind("<<ListboxSelect>>", lambda e: self.update_order())
        self.group = list_section("Столбцы GROUP BY", 3)
        ttk.Button(controls,text="ROLLUP / CUBE / GROUPING SETS",command=lambda:self.safe(self.grouping_dialog)).pack(fill="x",pady=3)
        self.grouping_label=tk.StringVar(value="Обычный GROUP BY")
        ttk.Label(controls,textvariable=self.grouping_label,wraplength=260).pack(anchor="w")
        ttk.Button(controls,text="Сбросить расширенную группировку",command=self.clear_grouping).pack(fill="x",pady=2)
        ttk.Button(controls, text="Добавить агрегат", command=lambda: self.safe(self.add_aggregate)).pack(fill="x", pady=3)
        self.agg_label = tk.StringVar()
        ttk.Label(controls, textvariable=self.agg_label, wraplength=250).pack(anchor="w")
        ttk.Button(controls, text="Очистить агрегаты", command=self.clear_aggregates).pack(fill="x")
        ttk.Label(controls, text="Вычисляемые столбцы").pack(anchor="w", pady=(7, 0))
        expr_row = ttk.Frame(controls)
        expr_row.pack(fill="x")
        ttk.Button(expr_row, text="+ CASE", command=lambda: self.safe(self.case_dialog)).pack(side="left", padx=2)
        ttk.Button(expr_row, text="+ COALESCE / NULLIF", command=lambda: self.safe(self.null_dialog)).pack(side="left", padx=2)
        self.expression_list = tk.Listbox(controls, height=3, exportselection=False)
        self.expression_list.pack(fill="x")
        ttk.Button(controls, text="Удалить выражение", command=self.remove_expression).pack(fill="x")
        ttk.Button(controls, text="+ Оконная функция", command=lambda: self.safe(self.window_dialog)).pack(fill="x", pady=3)
        ttk.Label(controls, text="WHERE · фильтры через AND").pack(anchor="w", pady=(7, 0))
        self.filter_list = tk.Listbox(controls, height=3, exportselection=False)
        self.filter_list.pack(fill="x")
        row = ttk.Frame(controls)
        row.pack(fill="x")
        ttk.Button(row, text="+ Фильтр", command=lambda: self.safe(self.add_filter)).pack(side="left")
        ttk.Button(row, text="Убрать", command=self.remove_filter).pack(side="left")
        ttk.Button(controls, text="+ Вложенный SELECT", command=lambda: self.safe(self.add_subquery)).pack(fill="x", pady=3)
        ttk.Button(controls, text="HAVING / фильтр групп", command=lambda: self.safe(self.set_having)).pack(fill="x", pady=4)
        self.having = None
        self.having_label = tk.StringVar(value="HAVING: нет")
        ttk.Label(controls, textvariable=self.having_label, wraplength=250).pack(anchor="w")
        ttk.Button(controls, text="Сбросить HAVING", command=self.clear_having).pack(fill="x")
        ttk.Label(controls, text="ORDER BY").pack(anchor="w", pady=(7, 0))
        self.order_var, self.order_box = combo(controls, [""])
        self.order_box.pack(fill="x")
        self.direction, direction_box = combo(controls, ["ASC", "DESC"], "ASC")
        direction_box.pack(fill="x")
        ttk.Button(controls, text="Выполнить SELECT", command=lambda: self.safe(self.open_results)).pack(fill="x", pady=6)
        ttk.Button(top, text="Выполнить SELECT", command=lambda: self.safe(self.open_results)).pack(side="left", padx=4)
        ttk.Button(controls, text="Обновить список сортировки", command=self.update_order).pack(fill="x")
        ttk.Label(results, text="Результат · нажми заголовок для сортировки").pack(anchor="w")
        ttk.Button(results, text="Фильтры вычисленного результата", command=lambda: self.safe(self.output_filter_dialog)).pack(anchor="w", pady=3)
        ttk.Label(results, textvariable=self.output_filter_label, wraplength=600).pack(anchor="w")
        frame, self.tree, self.populate = table_view(results)
        frame.pack(fill="both", expand=True)
        ttk.Label(results, text="SQL запроса").pack(anchor="w", pady=(6, 0))
        self.sql_text = tk.Text(results, height=5, wrap="word", state="disabled")
        self.sql_text.pack(fill="x")

    def set_table(self):
        self.require()
        table = self.table_var.get()
        self.source = table_source(table)
        self.columns = [r[0] for r in self.db.columns(table)]
        self.source_label.set("Источник: " + table)
        self.reset_query()
        self.preview()

    def reset_query(self):
        self.conditions = []
        self.aggregates = []
        self.computed = []
        self.output_conditions = []
        self.update_output_filter_label()
        self.grouping = None
        self.grouping_label.set("Обычный GROUP BY")
        self.clear_having()
        self.fill_lists()

    def fill_lists(self):
        for box in (self.selected, self.group):
            box.delete(0, "end")
            for col in self.columns:
                box.insert("end", col)
        self.selected.selection_set(0, "end")
        self.filter_list.delete(0, "end")
        self.expression_list.delete(0, "end")
        self.update_result_filters()
        self.agg_label.set("")
        self.update_order()

    def selected_values(self, box):
        return [box.get(i) for i in box.curselection()]

    def update_order(self):
        values = self.output_columns()
        self.order_box.configure(values=[""] + values)
        if self.order_var.get() not in values:
            self.order_var.set("")

    def add_aggregate(self):
        if not self.columns:
            raise ValueError("Выбери источник.")
        def save(v):
            agg = Aggregate(v["fn"], v["col"], v["alias"])
            agg.sql()
            ident(agg.alias)
            if agg.alias in self.columns or agg.alias in [a.alias for a in self.aggregates] + [e.alias for e in self.computed]:
                raise ValueError("Псевдоним уже занят.")
            self.aggregates.append(agg)
            self.agg_label.set(", ".join(a.alias + "=" + a.sql() for a in self.aggregates))
            self.update_order()
        self.form("Агрегат", [("fn", "Функция", AGGS), ("col", "Столбец", ["*"]+self.columns),
                              ("alias", "Псевдоним", "total")], save)

    def clear_aggregates(self):
        self.aggregates = []
        self.agg_label.set("")
        self.clear_having()
        self.update_order()

    def add_filter(self, parent=None):
        if not self.columns:
            raise ValueError("Выбери источник.")
        def save(v):
            cond = Condition(v["col"], v["op"], v["value"])
            self.conditions.append(cond)
            self.filter_list.insert("end", f'{cond.column} {cond.op} {cond.value}')
            self.update_result_filters()
        self.form("Фильтр WHERE", [("col", "Столбец", self.columns),
                  ("op", "Оператор поиска", OPS), ("value", "Значение / шаблон", "")], save, parent)

    def remove_filter(self):
        for i in reversed(self.filter_list.curselection()):
            del self.conditions[i]
            self.filter_list.delete(i)
        self.update_result_filters()

    def set_having(self):
        if not self.aggregates:
            raise ValueError("Сначала добавь агрегат.")
        def save(v):
            agg = next(a for a in self.aggregates if a.alias == v["agg"])
            self.having = (agg, v["op"], v["value"])
            self.having_label.set(f'HAVING: {agg.alias} {v["op"]} {v["value"]}')
        self.form("HAVING", [("agg", "Агрегат", [a.alias for a in self.aggregates]),
                             ("op", "Сравнение", ["=", "<>", ">", ">=", "<", "<="]),
                             ("value", "Значение", "0")], save)

    def clear_having(self):
        self.having = None
        self.having_label.set("HAVING: нет")

    def current_query(self):
        self.require()
        if not self.source:
            raise ValueError("Выбери источник.")
        self.update_order()
        return select_sql(self.source, self.columns, self.selected_values(self.selected),
                                 self.conditions, self.selected_values(self.group), self.aggregates,
                                 self.having, self.order_var.get(), self.direction.get()=="DESC", self.computed,self.grouping,self.output_conditions)

    def preview(self):
        sql, params = self.current_query()
        names, rows = self.db.run(sql, params)
        self.populate(names, rows)
        self.sql_text.configure(state="normal")
        self.sql_text.delete("1.0", "end")
        self.sql_text.insert("1.0", sql + ("\nПараметры: " + repr(params) if params else ""))
        self.sql_text.configure(state="disabled")
        self.status.set(f"Получено строк: {len(rows)}")
        self.show_external_results(names, rows, sql, params)

    def build_schema(self):
        bar = ttk.Frame(self.schema)
        bar.pack(fill="x", pady=6)
        ttk.Label(bar, text="Таблица").pack(side="left")
        self.schema_var, self.schema_box = combo(bar)
        self.schema_box.pack(side="left", padx=8)
        self.schema_box.bind("<<ComboboxSelected>>", lambda e: self.safe(self.refresh_schema))
        ttk.Button(bar, text="Создать таблицу", command=lambda: self.safe(self.create_table)).pack(side="left")
        self.schema_tree_frame, self.schema_tree, self.schema_pop = table_view(self.schema)
        self.schema_tree_frame.pack(fill="both", expand=True, pady=5)
        actions = ttk.LabelFrame(self.schema, text="Изменить структуру", padding=8)
        actions.pack(fill="x", pady=6)
        for i, (label, action) in enumerate((
            ("Добавить столбец", "add"), ("Удалить столбец", "drop"),
            ("Переименовать столбец", "rename_col"), ("Переименовать таблицу", "rename_table"),
            ("Изменить тип", "type"), ("Добавить ограничение", "constraint"),
            ("Удалить ограничение", "drop_constraint"), ("Убрать NOT NULL", "nullable")
        )):
            ttk.Button(actions, text=label, command=lambda a=action: self.safe(lambda: self.alter(a))).grid(
                row=i//4, column=i%4, padx=4, pady=4, sticky="ew")
        for i in range(4):
            actions.columnconfigure(i, weight=1)
        ttk.Label(self.schema, text="Ограничения таблицы").pack(anchor="w")
        self.constraint_list = tk.Listbox(self.schema, height=5)
        self.constraint_list.pack(fill="x")

    def refresh_schema(self):
        self.constraint_list.delete(0, "end")
        table = self.schema_var.get()
        if not self.db or not table:
            self.schema_pop([], [])
            return
        self.schema_pop(["Столбец", "Тип", "NULL"], self.db.columns(table))
        for name, definition in self.db.constraints(table):
            self.constraint_list.insert("end", f"{name}  {definition}")

    def create_table(self):
        self.table_creator()

    def alter(self, action):
        self.require()
        table = self.schema_var.get()
        if not table:
            raise ValueError("Выбери таблицу.")
        t = ident(table)
        cols = [r[0] for r in self.db.columns(table)]
        constraints = [r[0] for r in self.db.constraints(table)]
        custom_types = self.type_names()
        available_types = list(TYPES) + custom_types
        colfield = ("col", "Столбец", cols)
        fields = {
            "add": [("name", "Имя столбца", ""), ("type", "Тип", available_types)],
            "drop": [colfield],
            "rename_col": [colfield, ("name", "Новое имя", "")],
            "rename_table": [("name", "Новое имя таблицы", "")],
            "type": [colfield, ("type", "Новый тип", available_types)],
            "drop_constraint": [("name", "Ограничение", constraints)],
            "nullable": [colfield],
        }
        if action == "constraint":
            self.constraint_dialog(t)
            return
        def save(v):
            c = ident(v["col"]) if "col" in v else ""
            if action == "add":
                sql = f"ALTER TABLE {t} ADD COLUMN {ident(v['name'])} {type_sql(v['type'], custom_types)}"
            elif action == "drop":
                sql = f"ALTER TABLE {t} DROP COLUMN {c}"
            elif action == "rename_col":
                sql = f"ALTER TABLE {t} RENAME COLUMN {c} TO {ident(v['name'])}"
            elif action == "rename_table":
                sql = f"ALTER TABLE {t} RENAME TO {ident(v['name'])}"
            elif action == "type":
                dtype = type_sql(v['type'], custom_types)
                sql = f"ALTER TABLE {t} ALTER COLUMN {c} TYPE {dtype} USING {c}::{dtype}"
            elif action == "drop_constraint":
                sql = f"ALTER TABLE {t} DROP CONSTRAINT {ident(v['name'])}"
            else:
                sql = f"ALTER TABLE {t} ALTER COLUMN {c} DROP NOT NULL"
            if action in ("drop", "drop_constraint") and not messagebox.askyesno("Подтверждение", sql + "\nПродолжить?", parent=self):
                raise ValueError("Операция отменена.")
            self.db.run(sql)
            self.refresh()
            self.status.set("Структура изменена")
        self.form("ALTER TABLE", fields[action], save)

    def constraint_dialog(self, table_sql):
        kinds = ["CHECK", "NOT NULL", "UNIQUE", "FOREIGN KEY"]
        win = tk.Toplevel(self)
        win.title("Добавить ограничение")
        win.transient(self)
        win.grab_set()
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)
        cols = [r[0] for r in self.db.columns(self.schema_var.get())]
        kind, kb = combo(body, kinds, kinds[0])
        name = tk.StringVar(value="constraint_name")
        col, cb = combo(body, cols, cols[0] if cols else "")
        expr = tk.StringVar()
        ref, rb = combo(body, self.tables, self.tables[0] if self.tables else "")
        refcol, rcb = combo(body, [])
        def ref_refresh(event=None):
            choices = [r[0] for r in self.db.columns(ref.get())] if ref.get() else []
            rcb.configure(values=choices)
            refcol.set(choices[0] if choices else "")
        rb.bind("<<ComboboxSelected>>", lambda e: self.safe(ref_refresh))
        ref_refresh()
        widgets = [("Тип", kb), ("Имя ограничения", ttk.Entry(body, textvariable=name)),
                   ("Столбец (для NOT NULL / UNIQUE / FK)", cb),
                   ("Выражение CHECK", ttk.Entry(body, textvariable=expr)),
                   ("Таблица FK", rb), ("Столбец FK", rcb)]
        for i, (label, widget) in enumerate(widgets):
            ttk.Label(body, text=label).grid(row=i, column=0, sticky="w", padx=4, pady=4)
            widget.grid(row=i, column=1, sticky="ew", padx=4, pady=4)
        def save():
            try:
                k = kind.get()
                if k == "NOT NULL":
                    sql = f"ALTER TABLE {table_sql} ALTER COLUMN {ident(col.get())} SET NOT NULL"
                else:
                    prefix = f"ALTER TABLE {table_sql} ADD CONSTRAINT {ident(name.get())} "
                    if k == "CHECK":
                        sql = prefix + f"CHECK ({check_expression(expr.get())})"
                    elif k == "UNIQUE":
                        sql = prefix + f"UNIQUE ({ident(col.get())})"
                    else:
                        sql = prefix + f"FOREIGN KEY ({ident(col.get())}) REFERENCES {ident(ref.get())} ({ident(refcol.get())})"
                self.db.run(sql)
                self.refresh()
                self.status.set("Ограничение добавлено")
                win.destroy()
            except Exception as exc:
                messagebox.showerror("Ошибка", str(exc), parent=win)
        ttk.Button(body, text="Добавить", command=save).grid(row=len(widgets), column=1, sticky="e", pady=6)

    def build_joins(self):
        panel = ttk.LabelFrame(self.joins, text="Связь таблиц", padding=12)
        panel.pack(fill="x")
        self.left_var, self.left_box = combo(panel)
        self.right_var, self.right_box = combo(panel)
        self.lcol, self.lcol_box = combo(panel)
        self.rcol, self.rcol_box = combo(panel)
        self.kind, kind_box = combo(panel, ["INNER", "LEFT", "RIGHT", "FULL"], "INNER")
        for i, (label, box) in enumerate((("Левая таблица", self.left_box), ("Поле слева", self.lcol_box),
                                          ("Правая таблица", self.right_box), ("Поле справа", self.rcol_box),
                                          ("Тип JOIN", kind_box))):
            ttk.Label(panel, text=label).grid(row=i, column=0, sticky="w", pady=4)
            box.grid(row=i, column=1, sticky="ew", padx=8, pady=4)
        self.left_box.bind("<<ComboboxSelected>>", lambda e: self.safe(self.refresh_join))
        self.right_box.bind("<<ComboboxSelected>>", lambda e: self.safe(self.refresh_join))
        ttk.Button(panel, text="Показать JOIN в конструкторе", command=lambda: self.safe(self.use_join)).grid(
            row=5, column=1, sticky="ew", pady=8)
        ttk.Label(self.joins, text="После соединения доступны фильтры, сортировка и группировка на вкладке выборки.",
                  wraplength=650).pack(anchor="w", pady=10)

    def refresh_join(self):
        if not self.db:
            return
        for table, box, var in ((self.left_var.get(), self.lcol_box, self.lcol),
                                (self.right_var.get(), self.rcol_box, self.rcol)):
            cols = [r[0] for r in self.db.columns(table)] if table else []
            box.configure(values=cols)
            if var.get() not in cols:
                var.set(cols[0] if cols else "")

    def use_join(self):
        self.require()
        left, right = self.left_var.get(), self.right_var.get()
        lc = [r[0] for r in self.db.columns(left)]
        rc = [r[0] for r in self.db.columns(right)]
        source, cols = join_source(left, right, self.lcol.get(), self.rcol.get(), self.kind.get(), lc, rc)
        self.source, self.columns = source, cols
        self.source_label.set(f"Источник: {left} {self.kind.get()} JOIN {right}")
        self.reset_query()
        self.book.select(self.data)
        self.preview()

    def strings(self):
        self.require()
        if not self.source:
            raise ValueError("Выбери источник.")
        win = tk.Toplevel(self)
        win.title("Строковые функции")
        win.geometry("700x440")
        panel = ttk.Frame(win, padding=10)
        panel.pack(fill="x")
        col, cb = combo(panel, self.columns, self.columns[0])
        op, ob = combo(panel, ["UPPER", "LOWER", "SUBSTRING", "TRIM", "LPAD", "RPAD", "CONCAT", "||"], "UPPER")
        second, sb = combo(panel, [""] + self.columns, "")
        arg1, arg2 = tk.StringVar(value="1"), tk.StringVar(value="5")
        for i, (label, widget) in enumerate((("Столбец", cb), ("Функция", ob),
                ("Начало / длина / текст", ttk.Entry(panel, textvariable=arg1)),
                ("Длина / символ заполнения", ttk.Entry(panel, textvariable=arg2)),
                ("Второй столбец для CONCAT / ||", sb))):
            ttk.Label(panel, text=label).grid(row=i, column=0, sticky="w")
            widget.grid(row=i, column=1, sticky="ew", padx=8, pady=2)
        frame, tree, populate = table_view(win)
        frame.pack(fill="both", expand=True, padx=10, pady=8)
        def execute():
            try:
                sql, params = string_sql(self.source, col.get(), op.get(), [arg1.get(), arg2.get()], second.get())
                names, rows = self.db.run(sql, params)
                populate(names, rows)
                query.set(sql)
            except Exception as exc:
                messagebox.showerror("Ошибка", str(exc), parent=win)
        query = tk.StringVar()
        ttk.Button(panel, text="Преобразовать", command=execute).grid(row=5, column=1, sticky="e")
        ttk.Label(win, textvariable=query, wraplength=670).pack(fill="x", padx=10)
        execute()

    def records(self):
        self.require()
        table = self.table_var.get()
        if not table:
            raise ValueError("Выбери таблицу.")
        cols = [r[0] for r in self.db.columns(table)]
        _, keys = self.db.run("""
            SELECT k.column_name FROM information_schema.table_constraints t
            JOIN information_schema.key_column_usage k
            ON t.constraint_catalog=k.constraint_catalog AND t.constraint_schema=k.constraint_schema
            AND t.constraint_name=k.constraint_name AND t.table_name=k.table_name
            WHERE t.table_schema='lab_sql' AND t.table_name=%s AND t.constraint_type='PRIMARY KEY'
            ORDER BY k.ordinal_position""", [table])
        pk = [r[0] for r in keys]
        win = tk.Toplevel(self)
        win.title("Записи · " + table)
        win.geometry("850x480")
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill="x")
        frame, tree, populate = table_view(win)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        rows = []
        def current():
            selected = tree.selection()
            if not selected:
                raise ValueError("Выбери запись.")
            # Tree item IDs remain stable when headings sort the view.
            index = int(selected[0].removeprefix("row"))
            return rows[index]
        def reload():
            nonlocal rows
            _, rows = self.db.run(f"SELECT {col_list(cols)} FROM {ident(table)}")
            populate(cols, [])
            for i, row in enumerate(rows):
                tree.insert("", "end", iid="row"+str(i), values=["NULL" if v is None else str(v) for v in row])
        def edit(insert):
            old = None if insert else current()
            if not insert and not pk:
                raise ValueError("Для редактирования нужен первичный ключ.")
            fields = [(c, c + " (\\N = NULL, \\D = по умолчанию)", "\\D" if insert else
                       ("\\N" if old[i] is None else str(old[i]))) for i, c in enumerate(cols)]
            def save(values):
                names = [c for c in cols if values[c] != "\\D"]
                args = [None if values[c] == "\\N" else values[c] for c in names]
                if insert:
                    sql = (f"INSERT INTO {ident(table)} ({col_list(names)}) VALUES ({', '.join(['%s']*len(names))})"
                           if names else f"INSERT INTO {ident(table)} DEFAULT VALUES")
                else:
                    if not names:
                        raise ValueError("Нет полей для обновления.")
                    sql = f"UPDATE {ident(table)} SET " + ", ".join(f"{ident(c)}=%s" for c in names)
                    sql += " WHERE " + " AND ".join(f"{ident(c)}=%s" for c in pk)
                    args += [old[cols.index(c)] for c in pk]
                self.db.run(sql, args)
                reload()
                self.preview()
            self.form("Добавить запись" if insert else "Изменить запись", fields, save)
        def delete():
            old = current()
            if not pk:
                raise ValueError("Для удаления нужен первичный ключ.")
            if messagebox.askyesno("Удалить запись?", "Удалить выбранную запись?", parent=win):
                where = " AND ".join(f"{ident(c)}=%s" for c in pk)
                self.db.run(f"DELETE FROM {ident(table)} WHERE {where}", [old[cols.index(c)] for c in pk])
                reload()
                self.preview()
        for label, fn in (("Добавить", lambda: edit(True)), ("Изменить", lambda: edit(False)),
                          ("Удалить", delete), ("Обновить", reload)):
            ttk.Button(bar, text=label, command=lambda f=fn: self.safe(f)).pack(side="left", padx=3)
        reload()


if __name__ == "__main__":
    App().mainloop()
