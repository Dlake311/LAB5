"""GUI-only construction of multidimensional reports, views and WITH queries."""
import tkinter as tk
from tkinter import ttk, messagebox
from core import Condition, Aggregate, AGGS, OPS, ident
from advanced_gui import field, modal, guard
from reports import (Grouping, Source, Join, Query, Block, compile_cte, relation,
                     list_relations, relation_columns, view_definition, create_view_sql, view_action_sql)


def read_only(widget, text):
    widget.configure(state='normal')
    widget.delete('1.0','end')
    widget.insert('1.0', text)
    widget.configure(state='disabled')


class ReportsGUI:
    def grouping_dialog(self):
        if not self.columns:
            raise ValueError("Выбери источник данных.")
        win, body, close = modal(self, "Расширенная группировка")
        mode, mode_box = field(body, 0, 'Операция', ['ROLLUP','CUBE','GROUPING SETS'])
        level, _ = field(body, 1, 'Столбец для ROLLUP/CUBE', self.columns)
        levels, sets = [], []
        selections = tk.Listbox(body, height=min(7, len(self.columns)), selectmode='multiple', exportselection=False)
        for col in self.columns:
            selections.insert('end', col)
        ttk.Label(body, text='Столбцы одного GROUPING SET').grid(row=3,column=0,sticky='nw',pady=4)
        selections.grid(row=3,column=1,sticky='ew',pady=4)
        entries = tk.Listbox(body, height=6, exportselection=False)
        entries.grid(row=5,column=0,columnspan=2,sticky='ew',pady=5)
        def display():
            entries.delete(0,'end')
            for item in sets if mode.get()=='GROUPING SETS' else levels:
                entries.insert('end', '('+', '.join(item)+')' if isinstance(item,tuple) else item)
        def add_level():
            if mode.get() == 'GROUPING SETS':
                raise ValueError('Для GROUPING SETS используй кнопку «Добавить набор».')
            if level.get() in levels:
                raise ValueError('Столбец уже добавлен.')
            levels.append(level.get()); display()
        def add_set(empty=False):
            if mode.get() != 'GROUPING SETS':
                raise ValueError('Выбери GROUPING SETS.')
            item = () if empty else tuple(selections.get(i) for i in selections.curselection())
            if not empty and not item:
                raise ValueError('Отметь столбцы набора или добавь общий итог отдельно.')
            if item in sets:
                raise ValueError('Такой набор уже добавлен.')
            sets.append(item); display()
        ttk.Button(body,text='+ Добавить уровень',command=lambda: guard(win,add_level)).grid(row=2,column=1,sticky='ew')
        row = ttk.Frame(body); row.grid(row=4,column=0,columnspan=2,sticky='ew')
        ttk.Button(row,text='+ Добавить набор',command=lambda: guard(win,add_set)).pack(side='left',padx=2)
        ttk.Button(row,text='+ Общий итог ()',command=lambda: guard(win,lambda: add_set(True))).pack(side='left',padx=2)
        def remove():
            target = sets if mode.get()=='GROUPING SETS' else levels
            for i in reversed(entries.curselection()): target.pop(i)
            display()
        ttk.Button(row,text='Удалить',command=remove).pack(side='left',padx=2)
        mask = tk.BooleanVar(value=True)
        ttk.Checkbutton(body,text='Добавить GROUPING() — маску уровня итогов',variable=mask).grid(row=6,column=0,columnspan=2,sticky='w')
        ttk.Label(body,text='Для ROLLUP важен порядок уровней сверху вниз. CUBE использует все комбинации.\nGROUPING SETS позволяет указать точный список наборов.',wraplength=460).grid(row=7,column=0,columnspan=2,sticky='w',pady=5)
        mode_box.bind('<<ComboboxSelected>>',lambda e: display())
        if self.grouping:
            mode.set(self.grouping.mode); levels.extend(self.grouping.levels); sets.extend(self.grouping.sets); mask.set(self.grouping.mask)
        else:
            levels.extend(self.selected_values(self.group))
        display()
        def save():
            group = Grouping(mode.get(),tuple(levels),tuple(sets),mask.get())
            clause = group.sql()
            self.grouping = group
            self.grouping_label.set(clause)
            # Keep SELECT valid by selecting grouped attributes by default.
            for box in (self.group,self.selected):
                box.selection_clear(0,'end')
                for i,col in enumerate(self.columns):
                    if col in group.columns: box.selection_set(i)
            self.update_order(); close()
        ttk.Button(body,text='Применить группировку',command=lambda: guard(win,save)).grid(row=8,column=1,sticky='e',pady=5)

    def clear_grouping(self):
        self.grouping = None
        self.grouping_label.set('Обычный GROUP BY')
        self.update_order()

    def build_views(self):
        bar = ttk.Frame(self.views); bar.pack(fill='x',pady=4)
        for label, fn in (('Создать VIEW / MATERIALIZED VIEW',self.create_view_dialog),('Обновить список',self.refresh_views),('Показать данные',self.show_view_data),('В SELECT',self.use_view)):
            ttk.Button(bar,text=label,command=lambda f=fn:self.safe(f)).pack(side='left',padx=3)
        frame,self.view_tree,self.view_pop = self._table_view(self.views)
        frame.pack(fill='both',expand=True,pady=4)
        self.view_tree.bind('<<TreeviewSelect>>',lambda e:self.safe(self.inspect_view))
        actions = ttk.Frame(self.views); actions.pack(fill='x',pady=4)
        for label,act in (('Изменить определение VIEW','replace'),('REFRESH MATERIALIZED VIEW','refresh'),('Переименовать','rename'),('Удалить','drop')):
            ttk.Button(actions,text=label,command=lambda a=act:self.safe(lambda:self.manage_view(a))).pack(side='left',padx=3)
        ttk.Label(self.views,text='Структура выбранного представления').pack(anchor='w')
        details,_,self.view_columns_pop = self._table_view(self.views); details.pack(fill='both',expand=True,pady=4)
        ttk.Label(self.views,text='Определение (только просмотр)').pack(anchor='w')
        self.view_sql = tk.Text(self.views,height=5,wrap='word',state='disabled'); self.view_sql.pack(fill='x')

    def refresh_views(self):
        self.require()
        self.view_pop(['Имя','Тип'],list_relations(self.db,True))
        self.view_columns_pop([],[]); read_only(self.view_sql,'')

    def selected_view(self):
        self.require()
        selected = self.view_tree.selection()
        if not selected:
            raise ValueError('Выбери представление из списка.')
        return self.view_tree.item(selected[0],'values')

    def inspect_view(self):
        if not self.view_tree.selection(): return
        name,kind = self.selected_view()
        self.view_columns_pop(['Столбец','Тип','NULL'],relation_columns(self.db,name))
        read_only(self.view_sql,view_definition(self.db,name))

    def view_query(self, source):
        if source == 'Конструктор CTE':
            if not self.cte_final: raise ValueError('Сначала построй итоговый CTE SELECT.')
            return compile_cte(self.cte_blocks,self.cte_final)
        return self.current_query()

    def create_view_dialog(self):
        self.require()
        def save(values):
            sql,params = self.view_query(values['source'])
            self.db.run(create_view_sql(values['name'],values['kind'],sql,params))
            self.refresh_views(); self.status.set('Представление создано')
        self.form('Создать представление',[('name','Имя','report_view'),('kind','Тип',['VIEW','MATERIALIZED VIEW']),('source','Источник определения',['Конструктор SELECT','Конструктор CTE'])],save)

    def manage_view(self, action):
        name,kind = self.selected_view()
        def run(sql):
            self.db.run(sql); self.refresh_views(); self.status.set('Операция выполнена')
        if action=='replace':
            if kind!='VIEW': raise ValueError('Для материализованного представления используй REFRESH. Изменение определения требует создания нового объекта.')
            def replace(v):
                query,params=self.view_query(v['source'])
                run(create_view_sql(name,kind,query,params,True))
            self.form('Обновить определение VIEW',[('source','Новый запрос',['Конструктор SELECT','Конструктор CTE'])],replace)
        elif action=='rename':
            self.form('Переименовать',[('name','Новое имя','')],lambda v:run(view_action_sql(name,kind,'rename',v['name'])))
        elif action=='drop':
            if messagebox.askyesno('Удалить представление',f'Удалить {name} без CASCADE?',parent=self): run(view_action_sql(name,kind,'drop'))
        else:
            self.db.run(view_action_sql(name,kind,'refresh'))
            self.inspect_view(); self.status.set('Данные материализованного представления обновлены')

    def show_view_data(self):
        name,kind=self.selected_view()
        win=tk.Toplevel(self); win.title(f'{kind}: {name}'); win.geometry('850x500')
        frame,_,pop=self._table_view(win); frame.pack(fill='both',expand=True,padx=8,pady=8)
        def reload(): pop(*self.db.run(f'SELECT * FROM {relation(name)}'))
        ttk.Button(win,text='Перечитать данные',command=lambda:guard(win,reload)).pack(pady=5)
        guard(win,reload)

    def use_view(self):
        name,kind=self.selected_view()
        self.source=relation(name); self.columns=[r[0] for r in relation_columns(self.db,name)]
        self.table_var.set(''); self.source_label.set(f'Источник: {kind} {name}')
        self.reset_query(); self.book.select(self.data); self.preview()

    def build_cte(self):
        self.cte_blocks=[]; self.cte_final=None
        bar=ttk.Frame(self.cte); bar.pack(fill='x',pady=4)
        for label,fn in (('+ Блок WITH',self.add_cte),('Удалить блок',self.remove_cte),('Очистить',self.clear_cte),('Итоговый SELECT',self.build_cte_final),('Выполнить WITH',self.run_cte)):
            ttk.Button(bar,text=label,command=lambda f=fn:self.safe(f)).pack(side='left',padx=3)
        ttk.Label(self.cte,text='Блоки WITH — порядок выполнения и доступности имён').pack(anchor='w')
        blocks,self.cte_tree,self.cte_pop=self._table_view(self.cte); blocks.pack(fill='both',expand=True,pady=4)
        self.cte_tree.bind('<<TreeviewSelect>>',lambda e:self.safe(self.inspect_cte))
        self.cte_label=tk.StringVar(value='Итоговый SELECT не задан')
        ttk.Label(self.cte,textvariable=self.cte_label).pack(anchor='w',pady=4)
        result,_,self.cte_result=self._table_view(self.cte); result.pack(fill='both',expand=True,pady=4)
        ttk.Label(self.cte,text='SQL (только просмотр)').pack(anchor='w')
        self.cte_sql=tk.Text(self.cte,height=6,wrap='word',state='disabled'); self.cte_sql.pack(fill='x')
        self.refresh_cte()

    def refresh_cte(self):
        self.cte_pop(['Имя CTE','Источник','Столбцы'],[(b.name,self.source_label_text(b.query.source),', '.join(b.query.columns)) for b in self.cte_blocks])
        self.cte_label.set('Итоговый SELECT: '+self.source_label_text(self.cte_final.source) if self.cte_final else 'Итоговый SELECT не задан')
        self.cte_result([],[])
        read_only(self.cte_sql,'')

    @staticmethod
    def source_label_text(s):
        return f'{s.left.name} {s.kind} JOIN {s.right.name}' if isinstance(s,Join) else s.name

    def inspect_cte(self):
        if not self.cte_tree.selection(): return
        name=self.cte_tree.item(self.cte_tree.selection()[0],'values')[0]
        block=next(b for b in self.cte_blocks if b.name==name)
        sql,params=block.query.sql(); read_only(self.cte_sql,f'{block.name} AS ({sql})\nПараметры: {params}')

    def get_cte_sources(self):
        self.require()
        sources={f'{kind}: {name}':Source(name,tuple(r[0] for r in relation_columns(self.db,name))) for name,kind in list_relations(self.db)}
        sources.update({f'CTE: {b.name}':Source(b.name,tuple(b.query.columns),True) for b in self.cte_blocks})
        return sources

    def add_cte(self):
        def save(name,query):
            ident(name)
            if any(b.name==name for b in self.cte_blocks): raise ValueError('Имя блока уже используется.')
            self.cte_blocks.append(Block(name,query)); self.cte_final=None; self.refresh_cte()
        self.cte_query_form(save,True)

    def remove_cte(self):
        selected=self.cte_tree.selection()
        if not selected: raise ValueError('Выбери блок.')
        name=self.cte_tree.item(selected[0],'values')[0]
        if any(name in b.query.source.deps for b in self.cte_blocks): raise ValueError('Сначала удали блоки, которые используют этот CTE.')
        self.cte_blocks=[b for b in self.cte_blocks if b.name!=name]; self.cte_final=None; self.refresh_cte()

    def clear_cte(self):
        self.cte_blocks=[]; self.cte_final=None; self.refresh_cte()

    def build_cte_final(self):
        if not self.cte_blocks: raise ValueError('Сначала создай CTE-блок.')
        def save(_,query):
            self.cte_final=query; self.refresh_cte()
            sql,params=compile_cte(self.cte_blocks,query); read_only(self.cte_sql,sql+'\nПараметры: '+repr(params))
        self.cte_query_form(save,False)

    def run_cte(self):
        self.require()
        if not self.cte_final: raise ValueError('Сначала построй итоговый SELECT.')
        sql,params=compile_cte(self.cte_blocks,self.cte_final)
        names,rows=self.db.run(sql,params); self.cte_result(names,rows)
        read_only(self.cte_sql,sql+'\nПараметры: '+repr(params)); self.status.set(f'WITH: получено строк {len(rows)}')

    def cte_query_form(self, callback, named):
        sources=self.get_cte_sources()
        if not sources: raise ValueError('Нет таблиц или представлений.')
        win,body,close=modal(self,'Блок CTE' if named else 'Итоговый SELECT из WITH')
        win.geometry('850x680'); body.columnconfigure(0,weight=1); body.columnconfigure(1,weight=1); body.rowconfigure(1,weight=1)
        source_panel=ttk.LabelFrame(body,text='Источник и JOIN',padding=8); source_panel.grid(row=0,column=0,columnspan=2,sticky='ew',pady=4)
        names=list(sources); initial=names[0] if named else next((n for n in names if n.startswith('CTE:')),names[0])
        name, name_widget=field(source_panel,0,'Имя блока',initial=f'block_{len(self.cte_blocks)+1}')
        if not named: name_widget.configure(state='disabled')
        left,lb=field(source_panel,1,'FROM',names,initial)
        right,rb=field(source_panel,2,'JOIN (необязательно)',['— нет —']+names,'— нет —')
        kind,kb=field(source_panel,0,'Вид JOIN',['INNER','LEFT','RIGHT','FULL'],col=2)
        lc,lcb=field(source_panel,1,'Поле слева',[],col=2)
        rc,rcb=field(source_panel,2,'Поле справа',[],col=2)
        select_panel=ttk.LabelFrame(body,text='SELECT / GROUP BY',padding=8); select_panel.grid(row=1,column=0,sticky='nsew',padx=(0,4))
        ttk.Label(select_panel,text='Отметь выводимые столбцы').pack(anchor='w')
        selected=tk.Listbox(select_panel,height=7,selectmode='multiple',exportselection=False); selected.pack(fill='both',expand=True)
        ttk.Label(select_panel,text='Отметь столбцы GROUP BY').pack(anchor='w',pady=(5,0))
        group=tk.Listbox(select_panel,height=5,selectmode='multiple',exportselection=False); group.pack(fill='both',expand=True)
        side=ttk.Frame(body); side.grid(row=1,column=1,sticky='nsew'); side.columnconfigure(0,weight=1)
        fp=ttk.LabelFrame(side,text='WHERE (AND)',padding=6); fp.grid(row=0,column=0,sticky='ew')
        fcol,fcb=field(fp,0,'Столбец',[]); fop,_=field(fp,1,'Оператор',OPS); fval,_=field(fp,2,'Значение')
        fentries=tk.Listbox(fp,height=3,exportselection=False); fentries.grid(row=4,column=0,columnspan=2,sticky='ew',pady=4)
        filters=[]; aggregates=[]; current=[]
        def add_filter():
            c=Condition(fcol.get(),fop.get(),fval.get()); c.sql(); filters.append(c); fentries.insert('end',f'{c.column} {c.op} {c.value}')
        def delete_item(box,items):
            for i in reversed(box.curselection()): items.pop(i); box.delete(i)
        ttk.Button(fp,text='+ Условие',command=lambda:guard(win,add_filter)).grid(row=3,column=0,sticky='ew')
        ttk.Button(fp,text='Удалить',command=lambda:delete_item(fentries,filters)).grid(row=3,column=1,sticky='ew')
        ap=ttk.LabelFrame(side,text='Агрегаты',padding=6); ap.grid(row=1,column=0,sticky='ew',pady=5)
        fn,_=field(ap,0,'Функция',AGGS); acol,acb=field(ap,1,'Столбец',[]); alias,_=field(ap,2,'Имя результата',initial='total')
        aentries=tk.Listbox(ap,height=3,exportselection=False); aentries.grid(row=4,column=0,columnspan=2,sticky='ew',pady=4)
        def add_agg():
            a=Aggregate(fn.get(),acol.get(),alias.get()); a.sql(); ident(a.alias)
            if a.alias in current or any(x.alias==a.alias for x in aggregates): raise ValueError('Псевдоним уже занят.')
            aggregates.append(a); aentries.insert('end',f'{a.alias}: {a.sql()}')
        ttk.Button(ap,text='+ Агрегат',command=lambda:guard(win,add_agg)).grid(row=3,column=0,sticky='ew')
        ttk.Button(ap,text='Удалить',command=lambda:delete_item(aentries,aggregates)).grid(row=3,column=1,sticky='ew')
        def source():
            return sources[left.get()] if right.get()=='— нет —' else Join(sources[left.get()],sources[right.get()],lc.get(),rc.get(),kind.get())
        def sync():
            lcols=sources[left.get()].columns; rcols=() if right.get()=='— нет —' else sources[right.get()].columns
            for var,box,cols in ((lc,lcb,lcols),(rc,rcb,rcols)):
                box.configure(values=cols); var.set(cols[0] if cols else '')
            current[:]=source().columns
            for box in (selected,group):
                box.delete(0,'end')
                for c in current: box.insert('end',c)
            selected.selection_set(0,'end')
            for var,box,cols in ((fcol,fcb,current),(acol,acb,['*']+current)):
                box.configure(values=cols); var.set(cols[0] if cols else '')
            filters.clear(); aggregates.clear(); fentries.delete(0,'end'); aentries.delete(0,'end')
        for box in (lb,rb): box.bind('<<ComboboxSelected>>',lambda e:guard(win,sync))
        sync()
        def save():
            query=Query(source(),tuple(selected.get(i) for i in selected.curselection()),tuple(filters),tuple(group.get(i) for i in group.curselection()),tuple(aggregates))
            query.sql(); callback(name.get(),query); close()
        ttk.Button(body,text='Сохранить блок' if named else 'Сохранить итоговый SELECT',command=lambda:guard(win,save)).grid(row=2,column=1,sticky='e',pady=6)
