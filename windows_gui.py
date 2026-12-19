"""Forms for window expressions and filtering calculated result columns."""
import tkinter as tk
from tkinter import ttk
from advanced_gui import field, modal, guard
from core import Condition, OPS
from windows import WindowExpression


class WindowsGUI:
    def window_dialog(self):
        if not self.columns:
            raise ValueError("Выбери источник данных.")
        win, body, close = modal(self, "Оконные функции — RANK / LAG / LEAD")
        body.columnconfigure(1, weight=1)
        function, function_box = field(body, 0, "Функция", ["RANK", "LAG", "LEAD"])
        alias, _ = field(body, 1, "Имя нового столбца", initial="row_rank")
        target, target_box = field(body, 2, "Столбец для LAG / LEAD", self.columns)
        ttk.Label(body, text="Смещение (строк)").grid(row=3, column=0, sticky="w", padx=4)
        offset = tk.StringVar(value="1")
        spin = ttk.Spinbox(body, from_=0, to=2147483647, textvariable=offset)
        spin.grid(row=3, column=1, sticky="ew", padx=4, pady=3)
        ttk.Label(body, text="PARTITION BY (необязательно)").grid(row=4, column=0, sticky="nw", padx=4)
        partitions = tk.Listbox(body, selectmode="multiple", exportselection=False, height=min(6, len(self.columns)))
        partitions.grid(row=4, column=1, sticky="ew", padx=4, pady=4)
        for column in self.columns:
            partitions.insert("end", column)
        order_column, _ = field(body, 5, "ORDER BY: столбец", self.columns)
        direction, _ = field(body, 6, "Направление", ["ASC", "DESC"])
        order = []
        entries = tk.Listbox(body, height=4, exportselection=False)
        entries.grid(row=8, column=0, columnspan=2, sticky="ew", pady=4)
        def display(selected=None):
            entries.delete(0, "end")
            for col, direct in order:
                entries.insert("end", f"{col} {direct}")
            if selected is not None:
                entries.selection_set(selected)
        def add():
            if any(col == order_column.get() for col, _ in order):
                raise ValueError("Этот столбец уже добавлен в ORDER BY.")
            order.append((order_column.get(), direction.get()))
            display(len(order)-1)
        def remove():
            if entries.curselection():
                order.pop(entries.curselection()[0])
                display()
        def move(delta):
            if entries.curselection():
                i = entries.curselection()[0]; j = i + delta
                if 0 <= j < len(order):
                    order[i], order[j] = order[j], order[i]
                    display(j)
        buttons = ttk.Frame(body)
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=3)
        for label, fn in (("+ Ключ сортировки", add), ("Удалить", remove), ("↑", lambda: move(-1)), ("↓", lambda: move(1))):
            ttk.Button(buttons, text=label, command=lambda f=fn: guard(win, f)).pack(side="left", padx=3)
        hint = tk.StringVar()
        ttk.Label(body, textvariable=hint, wraplength=480).grid(row=9, column=0, columnspan=2, sticky="w", pady=4)
        def sync(initial=False):
            rank = function.get() == "RANK"
            target_box.configure(state="disabled" if rank else "readonly")
            spin.configure(state="disabled" if rank else "normal")
            if not initial and alias.get() in ("row_rank", "previous_value", "next_value"):
                alias.set({"RANK":"row_rank","LAG":"previous_value","LEAD":"next_value"}[function.get()])
            hint.set("Одинаковые ключи получают одинаковый ранг, с пропусками."
                     if rank else "Смещение 1 — соседняя строка; за границей раздела результат NULL. Добавь уникальный ключ для однозначного порядка.")
        function_box.bind("<<ComboboxSelected>>", lambda e: sync())
        sync(True)
        def save():
            expr = WindowExpression(alias.get(), function.get(),
                                    tuple(partitions.get(i) for i in partitions.curselection()), tuple(order),
                                    target.get() if function.get() != "RANK" else "",
                                    int(offset.get()) if function.get() != "RANK" else 1)
            self.save_expression(expr)
            close()
        ttk.Button(body, text="Добавить оконную функцию в SELECT", command=lambda: guard(win, save)).grid(row=10,column=0,columnspan=2,sticky="e",pady=6)

    def output_columns(self):
        values = self.selected_values(self.selected) + [a.alias for a in self.aggregates] + [e.alias for e in self.computed]
        if self.grouping and self.grouping.mask and self.grouping.columns:
            values.append("grouping_mask")
        return list(dict.fromkeys(values))

    def update_output_filter_label(self):
        text = "После SELECT: " + (" AND ".join(f"{c.column} {c.op} {c.value}".rstrip() for c in self.output_conditions) or "нет фильтров")
        self.output_filter_label.set(text)

    def output_filter_dialog(self, parent=None):
        cols = self.output_columns()
        if not cols and not self.output_conditions:
            raise ValueError("Выбери выводимые столбцы.")
        win, body, close = modal(parent or self, "Фильтры вычисленного результата")
        ttk.Label(body, text="Условия применяются после расчёта оконных функций.\nРанги и соседние значения не пересчитываются.", wraplength=490).grid(row=0,column=0,columnspan=2,sticky="w",pady=5)
        col, _ = field(body, 1, "Столбец результата", cols)
        op, _ = field(body, 2, "Условие", OPS)
        value, _ = field(body, 3, "Значение / шаблон")
        filters = list(self.output_conditions)
        entries = tk.Listbox(body,height=5,exportselection=False)
        entries.grid(row=5,column=0,columnspan=2,sticky="ew",pady=4)
        def display():
            entries.delete(0,"end")
            for c in filters:
                entries.insert("end",f"{c.column} {c.op} {c.value}".rstrip())
        def add():
            if col.get() not in cols:
                raise ValueError("Выбери столбец результата.")
            c = Condition(col.get(),op.get(),value.get())
            c.sql(); filters.append(c); display()
        def remove():
            for i in reversed(entries.curselection()):
                filters.pop(i)
            display()
        def clear():
            filters.clear(); display()
        actions = ttk.Frame(body)
        actions.grid(row=4,column=0,columnspan=2,sticky="ew")
        for label, fn in (("+ Добавить условие",add),("Удалить",remove),("Очистить",clear)):
            ttk.Button(actions,text=label,command=lambda f=fn:guard(win,f)).pack(side="left",padx=3)
        def apply():
            previous = self.output_conditions
            self.output_conditions = filters
            try:
                self.preview()
            except Exception:
                self.output_conditions = previous
                raise
            self.update_output_filter_label()
            close()
        display()
        ttk.Button(body,text="Применить и выполнить SELECT",command=lambda:guard(win,apply)).grid(row=6,column=0,columnspan=2,sticky="e",pady=5)
