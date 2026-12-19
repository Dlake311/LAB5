"""GUI forms for subqueries, conditional expressions and PostgreSQL user types."""
import tkinter as tk
from tkinter import ttk, messagebox
from core import Condition, OPS, TYPES, ident
from advanced import (Subquery, CaseExpression, NullExpression, COMPARE, MODES,
                      list_types, type_details, type_sql, literal, create_enum_sql,
                      create_composite_sql, create_table_sql)


def field(parent, row, label, values=None, initial="", col=0, width=25):
    ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=4, pady=3)
    var = tk.StringVar(value=initial)
    if values is None:
        widget = ttk.Entry(parent, textvariable=var, width=width)
    else:
        widget = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width)
        if not initial and values:
            var.set(values[0])
    widget.grid(row=row, column=col+1, sticky="ew", padx=4, pady=3)
    return var, widget


def modal(parent, title):
    window = tk.Toplevel(parent)
    window.title(title)
    window.transient(parent)
    previous = parent.grab_current()
    window.grab_set()
    body = ttk.Frame(window, padding=12)
    body.pack(fill="both", expand=True)
    def close():
        window.destroy()
        if previous is not None and previous.winfo_exists():
            previous.grab_set()
    window.protocol("WM_DELETE_WINDOW", close)
    return window, body, close


def guard(window, action):
    try:
        return action()
    except Exception as exc:
        messagebox.showerror("Ошибка", str(exc), parent=window)


class AdvancedGUI:
    def subquery_dialog(self, columns, callback, parent=None):
        self.require()
        if not columns or not self.tables:
            raise ValueError("Выбери источник и создай таблицы.")
        parent = parent or self
        win, body, close = modal(parent, "Конструктор вложенного SELECT")
        body.columnconfigure(1, weight=1)
        mode, _ = field(body, 0, "Оператор", MODES)
        outer, _ = field(body, 1, "Столбец внешнего SELECT", columns)
        compare, _ = field(body, 2, "Сравнение (ANY / ALL)", COMPARE)
        table, table_box = field(body, 3, "Таблица подзапроса", self.tables)
        selected, selected_box = field(body, 4, "SELECT столбец (для ANY/ALL/IN)", [])
        corr_box = ttk.LabelFrame(body, text="Корреляция с внешней строкой", padding=7)
        corr_box.grid(row=5, column=0, columnspan=2, sticky="ew", pady=5)
        correlate = tk.BooleanVar()
        ttk.Checkbutton(corr_box, text="Связать внутренний и внешний столбцы", variable=correlate).grid(row=0, column=0, columnspan=2, sticky="w")
        inner, inner_box = field(corr_box, 1, "Внутренний столбец", [])
        corr_op, _ = field(corr_box, 2, "Сравнение", COMPARE)
        corr_outer, _ = field(corr_box, 3, "Внешний столбец", columns)
        filter_box = ttk.LabelFrame(body, text="WHERE внутри подзапроса (AND)", padding=7)
        filter_box.grid(row=6, column=0, columnspan=2, sticky="ew", pady=5)
        fcol, fcol_box = field(filter_box, 0, "Столбец", [])
        fop, _ = field(filter_box, 1, "Оператор", OPS)
        fval, _ = field(filter_box, 2, "Значение / шаблон", initial="")
        entries = tk.Listbox(filter_box, height=4, exportselection=False)
        entries.grid(row=4, column=0, columnspan=2, sticky="ew", pady=4)
        filters = []
        current_columns = []
        def append(item, label):
            filters.append(item)
            entries.insert("end", label)
        def add_condition():
            c = Condition(fcol.get(), fop.get(), fval.get())
            c.sql()
            append(c, f"{c.column} {c.op} {c.value}")
        def add_nested():
            self.subquery_dialog(current_columns, lambda item: append(item, item.label()), win)
        def remove():
            for i in reversed(entries.curselection()):
                filters.pop(i)
                entries.delete(i)
        buttons = ttk.Frame(filter_box)
        buttons.grid(row=3, column=0, columnspan=2, sticky="ew")
        for label, fn in (("+ Условие", add_condition), ("+ Ещё подзапрос", add_nested), ("Удалить", remove)):
            ttk.Button(buttons, text=label, command=lambda f=fn: guard(win, f)).pack(side="left", padx=2)
        def refresh():
            current_columns[:] = [r[0] for r in self.db.columns(table.get())]
            for var, box in ((selected, selected_box), (inner, inner_box), (fcol, fcol_box)):
                box.configure(values=current_columns)
                if var.get() not in current_columns:
                    var.set(current_columns[0] if current_columns else "")
            filters.clear()
            entries.delete(0, "end")
        table_box.bind("<<ComboboxSelected>>", lambda e: guard(win, refresh))
        refresh()
        def save():
            item = Subquery(mode.get(), table.get(), selected.get(), outer.get(), compare.get(),
                            tuple(f for f in filters if isinstance(f, Condition)),
                            (inner.get(), corr_op.get(), corr_outer.get()) if correlate.get() else (),
                            tuple(f for f in filters if isinstance(f, Subquery)))
            item.validate_outer(columns)
            item.sql()
            callback(item)
            close()
        ttk.Button(body, text="Добавить подзапрос", command=lambda: guard(win, save)).grid(row=7, column=1, sticky="e", pady=5)

    def add_subquery(self, parent=None):
        def save(item):
            self.conditions.append(item)
            self.filter_list.insert("end", item.label())
            self.update_result_filters()
        self.subquery_dialog(self.columns, save, parent)

    def open_results(self):
        self.require()
        if not self.source:
            raise ValueError("Выбери источник.")
        if getattr(self, "result_window", None) and self.result_window.winfo_exists():
            self.result_window.lift()
            self.preview()
            return
        win = self.result_window = tk.Toplevel(self)
        win.title("Вывод данных — фильтры, подзапросы и оконные функции")
        win.geometry("950x650")
        top = ttk.Frame(win, padding=8)
        top.pack(fill="x")
        ttk.Button(top, text="+ Подзапрос ANY / ALL / EXISTS", command=lambda: guard(win, lambda: self.add_subquery(win))).pack(side="left", padx=3)
        ttk.Button(top, text="+ Фильтр", command=lambda: guard(win, lambda: self.add_filter(win))).pack(side="left", padx=3)
        ttk.Button(top, text="Выполнить SELECT", command=lambda: guard(win, self.preview)).pack(side="right", padx=3)
        ttk.Button(top, text="Удалить выбранный фильтр", command=lambda: guard(win, self.remove_result_filter)).pack(side="left", padx=3)
        ttk.Label(win, text="Активные условия WHERE (AND)").pack(anchor="w", padx=8)
        self.result_filter_list = tk.Listbox(win, height=4, exportselection=False)
        self.result_filter_list.pack(fill="x", padx=8, pady=4)
        ttk.Button(win, text="Фильтры вычисленного результата", command=lambda: guard(win, lambda: self.output_filter_dialog(win))).pack(anchor="w", padx=8)
        ttk.Label(win, textvariable=self.output_filter_label, wraplength=850).pack(anchor="w", padx=8, pady=4)
        frame, _, self.result_populate = self._table_view(win)
        frame.pack(fill="both", expand=True, padx=8, pady=5)
        self.result_count = tk.StringVar()
        ttk.Label(win, textvariable=self.result_count).pack(anchor="w", padx=8)
        self.result_sql = tk.Text(win, height=5, wrap="word", state="disabled")
        self.result_sql.pack(fill="x", padx=8, pady=5)
        self.update_result_filters()
        guard(win, self.preview)

    def update_result_filters(self):
        if getattr(self, "result_window", None) and self.result_window.winfo_exists():
            self.result_filter_list.delete(0, "end")
            for item in self.filter_list.get(0, "end"):
                self.result_filter_list.insert("end", item)

    def remove_result_filter(self):
        for i in reversed(self.result_filter_list.curselection()):
            self.conditions.pop(i)
            self.filter_list.delete(i)
        self.update_result_filters()
        self.preview()

    def show_external_results(self, names, rows, sql, params):
        if getattr(self, "result_window", None) and self.result_window.winfo_exists():
            self.result_populate(names, rows)
            self.result_count.set(f"Строк: {len(rows)}")
            self.result_sql.configure(state="normal")
            self.result_sql.delete("1.0", "end")
            self.result_sql.insert("1.0", sql + ("\nПараметры: " + repr(params) if params else ""))
            self.result_sql.configure(state="disabled")

    def save_expression(self, expression):
        ident(expression.alias)
        if expression.alias in self.columns + [a.alias for a in self.aggregates] + [e.alias for e in self.computed]:
            raise ValueError("Псевдоним уже занят.")
        expression.sql()
        self.computed.append(expression)
        label = getattr(expression, "function", type(expression).__name__.replace('Expression',''))
        self.expression_list.insert("end", f"{expression.alias}: {label}")
        self.update_order()

    def remove_expression(self):
        for i in reversed(self.expression_list.curselection()):
            self.computed.pop(i)
            self.expression_list.delete(i)
        self.update_order()

    def case_dialog(self):
        if not self.columns:
            raise ValueError("Выбери источник.")
        win, body, close = modal(self, "CASE — вычисляемый столбец")
        alias, _ = field(body, 0, "Имя нового столбца", initial="category")
        col, _ = field(body, 1, "WHEN: столбец", self.columns)
        op, _ = field(body, 2, "WHEN: оператор", OPS)
        value, _ = field(body, 3, "WHEN: значение")
        result, _ = field(body, 4, "THEN: текст (\\N = NULL)")
        branches = []
        entries = tk.Listbox(body, height=5, exportselection=False)
        entries.grid(row=6, column=0, columnspan=2, sticky="ew", pady=5)
        def add():
            condition = Condition(col.get(), op.get(), value.get())
            condition.sql()
            branches.append((condition, None if result.get() == r"\N" else result.get()))
            entries.insert("end", f"WHEN {col.get()} {op.get()} {value.get()} THEN {result.get()}")
        def remove():
            for i in reversed(entries.curselection()):
                branches.pop(i)
                entries.delete(i)
        ttk.Button(body, text="+ WHEN / THEN", command=lambda: guard(win, add)).grid(row=5, column=0, sticky="ew", pady=3)
        ttk.Button(body, text="Удалить WHEN", command=remove).grid(row=5, column=1, sticky="ew", pady=3)
        otherwise, _ = field(body, 7, "ELSE: текст (\\N = NULL)", initial="\\N")
        def save():
            self.save_expression(CaseExpression(alias.get(), tuple(branches), None if otherwise.get() == r"\N" else otherwise.get()))
            close()
        ttk.Button(body, text="Добавить CASE в SELECT", command=lambda: guard(win, save)).grid(row=8, column=1, sticky="e", pady=5)

    def null_dialog(self):
        if not self.columns:
            raise ValueError("Выбери источник.")
        def save(values):
            self.save_expression(NullExpression(values['alias'], values['fn'], values['column'], None if values['value']==r"\N" else values['value']))
        self.form("COALESCE / NULLIF", [("fn", "Функция", ["COALESCE", "NULLIF"]),
                  ("column", "Столбец", self.columns), ("value", "Подстановка / сравнение", "0"),
                  ("alias", "Имя нового столбца", "null_result")], save)

    def available_types(self):
        self.require()
        return list(TYPES) + [name for name, kind in list_types(self.db)]

    def type_names(self):
        return [name for name, kind in list_types(self.db)]

    def build_types(self):
        top = ttk.Frame(self.types)
        top.pack(fill="x", pady=5)
        for label, fn in (("Создать ENUM", lambda: self.type_create("ENUM")),
                          ("Создать составной тип", lambda: self.type_create("COMPOSITE")),
                          ("Обновить", self.refresh_types)):
            ttk.Button(top, text=label, command=lambda f=fn: self.safe(f)).pack(side="left", padx=4)
        frame, self.types_tree, self.types_populate = self._table_view(self.types)
        frame.pack(fill="both", expand=True, pady=5)
        self.types_tree.bind("<<TreeviewSelect>>", lambda e: self.safe(self.refresh_type_details))
        ttk.Label(self.types, text="Значения ENUM / атрибуты составного типа").pack(anchor="w")
        detail_frame, self.type_detail_tree, self.type_detail_populate = self._table_view(self.types)
        detail_frame.pack(fill="both", expand=True, pady=5)
        bar = ttk.Frame(self.types)
        bar.pack(fill="x")
        for label, fn in (("Переименовать тип", lambda: self.manage_type("rename")),
                          ("Добавить значение / атрибут", lambda: self.manage_type("add")),
                          ("Переименовать значение / атрибут", lambda: self.manage_type("rename_item")),
                          ("Удалить атрибут", lambda: self.manage_type("drop_attr")),
                          ("Удалить тип", lambda: self.manage_type("drop"))):
            ttk.Button(bar, text=label, command=lambda f=fn: self.safe(f)).pack(side="left", padx=3)
        ttk.Label(self.types, text="Удаление отдельного значения ENUM PostgreSQL не поддерживает. Тип удаляется без CASCADE.", wraplength=950).pack(anchor="w", pady=8)

    def refresh_types(self):
        self.require()
        self.types_populate(["Имя типа", "Вид"], list_types(self.db))
        self.type_detail_populate([], [])

    def selected_type(self):
        selected = self.types_tree.selection()
        if not selected:
            raise ValueError("Выбери пользовательский тип.")
        return self.types_tree.item(selected[0], "values")

    def refresh_type_details(self):
        if not self.types_tree.selection():
            self.type_detail_populate([], [])
            return
        name, kind = self.selected_type()
        self.type_detail_populate(["Значение"] if kind=="ENUM" else ["Атрибут", "Тип"], type_details(self.db, name, kind))

    def type_create(self, kind):
        self.require()
        win, body, close = modal(self, f"Создать {kind}")
        name, _ = field(body, 0, "Имя типа")
        value, _ = field(body, 1, "Значение" if kind=="ENUM" else "Атрибут")
        custom = self.type_names()
        if kind == "COMPOSITE":
            dtype, _ = field(body, 2, "Тип атрибута", list(TYPES)+custom)
        entries = tk.Listbox(body, height=6, exportselection=False)
        entries.grid(row=4, column=0, columnspan=2, sticky="ew", pady=5)
        elements = []
        def add():
            item = value.get() if kind=="ENUM" else (value.get(), dtype.get())
            if kind=="COMPOSITE":
                ident(item[0])
            if (item in elements if kind=="ENUM" else any(e[0]==item[0] for e in elements)):
                raise ValueError("Такой элемент уже добавлен.")
            elements.append(item)
            entries.insert("end", item if kind=="ENUM" else f"{item[0]} : {item[1]}")
            value.set("")
        def remove():
            for i in reversed(entries.curselection()):
                elements.pop(i)
                entries.delete(i)
        ttk.Button(body, text="Добавить в список", command=lambda: guard(win, add)).grid(row=3, column=0, sticky="ew")
        ttk.Button(body, text="Удалить из списка", command=remove).grid(row=3, column=1, sticky="ew")
        def save():
            self.db.run(create_enum_sql(name.get(), elements) if kind=="ENUM" else create_composite_sql(name.get(), elements, custom))
            self.refresh_types()
            self.status.set("Пользовательский тип создан")
            close()
        ttk.Button(body, text="Создать тип", command=lambda: guard(win, save)).grid(row=5, column=1, sticky="e", pady=5)

    def manage_type(self, action):
        name, kind = self.selected_type()
        target = 'lab_sql.' + ident(name)
        details = [row[0] for row in type_details(self.db, name, kind)]
        custom = self.type_names()
        def execute(sql):
            self.db.run(sql)
            self.refresh_types()
            self.refresh_schema()
            self.status.set("Тип изменён")
        if action=="drop":
            if messagebox.askyesno("Удалить тип", f"Удалить {name}? Связанные объекты не будут удалены.", parent=self):
                execute(f"DROP TYPE {target} RESTRICT")
        elif action=="rename":
            self.form("Переименовать тип", [("new", "Новое имя", "")], lambda v: execute(f"ALTER TYPE {target} RENAME TO {ident(v['new'])}"))
        elif action=="add":
            if kind=="ENUM":
                self.form("Добавить значение ENUM", [("value", "Значение", "")], lambda v: execute(f"ALTER TYPE {target} ADD VALUE {literal(v['value'])}"))
            else:
                self.form("Добавить атрибут", [("name", "Имя", ""), ("type", "Тип", list(TYPES)+custom)],
                          lambda v: execute(f"ALTER TYPE {target} ADD ATTRIBUTE {ident(v['name'])} {type_sql(v['type'], custom)}"))
        elif action=="rename_item":
            if not details:
                raise ValueError("Нет элементов.")
            if kind=="ENUM":
                self.form("Переименовать значение", [("old", "Значение", details), ("new", "Новое значение", "")],
                          lambda v: execute(f"ALTER TYPE {target} RENAME VALUE {literal(v['old'])} TO {literal(v['new'])}"))
            else:
                self.form("Переименовать атрибут", [("old", "Атрибут", details), ("new", "Новое имя", "")],
                          lambda v: execute(f"ALTER TYPE {target} RENAME ATTRIBUTE {ident(v['old'])} TO {ident(v['new'])}"))
        elif action=="drop_attr":
            if kind!="COMPOSITE":
                raise ValueError("PostgreSQL не поддерживает удаление отдельного значения ENUM.")
            if not details:
                raise ValueError("Нет атрибутов.")
            def drop(v):
                if messagebox.askyesno("Удалить атрибут", f"Удалить {v['old']}?", parent=self):
                    execute(f"ALTER TYPE {target} DROP ATTRIBUTE {ident(v['old'])} RESTRICT")
            self.form("Удалить атрибут", [("old", "Атрибут", details)], drop)

    def table_creator(self):
        self.require()
        win, body, close = modal(self, "Создать таблицу")
        custom = self.type_names()
        name, _ = field(body, 0, "Имя таблицы")
        col, _ = field(body, 1, "Имя столбца", initial="id")
        dtype, _ = field(body, 2, "Тип данных", list(TYPES)+custom, "integer")
        pk, nn = tk.BooleanVar(value=True), tk.BooleanVar()
        ttk.Checkbutton(body, text="PRIMARY KEY", variable=pk).grid(row=3, column=0, sticky="w")
        ttk.Checkbutton(body, text="NOT NULL", variable=nn).grid(row=3, column=1, sticky="w")
        columns = []
        entries = tk.Listbox(body, height=7, exportselection=False)
        entries.grid(row=5, column=0, columnspan=2, sticky="ew", pady=5)
        def add():
            ident(col.get())
            if any(row[0]==col.get() for row in columns):
                raise ValueError("Столбец уже добавлен.")
            columns.append((col.get(), dtype.get(), pk.get(), nn.get()))
            entries.insert("end", f"{col.get()} : {dtype.get()}" + (" PK" if pk.get() else "") + (" NOT NULL" if nn.get() else ""))
            col.set("")
            pk.set(False)
            nn.set(False)
        def remove():
            for i in reversed(entries.curselection()):
                columns.pop(i)
                entries.delete(i)
        ttk.Button(body, text="+ Столбец", command=lambda: guard(win, add)).grid(row=4, column=0, sticky="ew", pady=4)
        ttk.Button(body, text="Удалить из списка", command=remove).grid(row=4, column=1, sticky="ew", pady=4)
        def save():
            self.db.run(create_table_sql(name.get(), columns, custom))
            self.refresh()
            close()
        ttk.Button(body, text="Создать таблицу", command=lambda: guard(win, save)).grid(row=6, column=1, sticky="e", pady=5)
