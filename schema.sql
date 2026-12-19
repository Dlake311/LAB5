CREATE SCHEMA IF NOT EXISTS lab_sql;
CREATE TABLE IF NOT EXISTS lab_sql.departments (
    id integer PRIMARY KEY,
    name text NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS lab_sql.employees (
    id integer PRIMARY KEY,
    name text NOT NULL,
    salary numeric(12,2) CHECK (salary >= 0),
    department_id integer REFERENCES lab_sql.departments(id)
);
INSERT INTO lab_sql.departments (id, name) VALUES
    (1, 'Разработка'), (2, 'Дизайн'), (3, 'Поддержка'), (4, 'Маркетинг')
ON CONFLICT DO NOTHING;

-- Demo for multidimensional grouping and report views (does not alter previous tables).
CREATE TABLE IF NOT EXISTS lab_sql.sales (
    id integer PRIMARY KEY,
    region text NOT NULL,
    category text NOT NULL,
    sale_year integer NOT NULL,
    amount numeric(12,2) NOT NULL CHECK (amount >= 0)
);
INSERT INTO lab_sql.sales (id,region,category,sale_year,amount) VALUES
    (1,'Урал','Техника',2025,120000), (2,'Урал','Мебель',2025,50000),
    (3,'Урал','Техника',2026,140000), (4,'Центр','Техника',2025,180000),
    (5,'Центр','Мебель',2026,90000), (6,'Центр','Мебель',2025,70000),
    (7,'Сибирь','Техника',2026,110000), (8,'Сибирь','Мебель',2026,60000)
ON CONFLICT DO NOTHING;
INSERT INTO lab_sql.employees (id, name, salary, department_id) VALUES
    (1, 'Анна', 95000, 1), (2, 'Иван', 80000, 1),
    (3, 'Мария', 72000, 2), (4, 'Олег', 65000, 3),
    (5, 'Елена', 88000, 2), (6, 'Павел', 61000, NULL)
ON CONFLICT DO NOTHING;
