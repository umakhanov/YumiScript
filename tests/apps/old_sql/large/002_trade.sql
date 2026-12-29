CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    tax_number TEXT NOT NULL DEFAULT '',
    price_list TEXT NOT NULL DEFAULT 'standard',
    credit_limit INTEGER NOT NULL DEFAULT 0,
    pay_days INTEGER NOT NULL DEFAULT 14,
    owner_id INTEGER REFERENCES users (id),
    archived INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL
);
CREATE INDEX customers_name ON customers (name);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    due TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL
);
CREATE INDEX notes_due ON notes (done, due);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    price INTEGER NOT NULL CHECK (price >= 0),
    cost INTEGER NOT NULL DEFAULT 0 CHECK (cost >= 0),
    vat INTEGER NOT NULL DEFAULT 2100,
    low_stock INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE discounts (
    id INTEGER PRIMARY KEY,
    price_list TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    from_count INTEGER NOT NULL DEFAULT 1,
    rate INTEGER NOT NULL CHECK (rate BETWEEN 0 AND 10000),
    UNIQUE (price_list, category, from_count)
);
CREATE TABLE moves (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products (id),
    count INTEGER NOT NULL CHECK (count <> 0),
    reason TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    cost INTEGER NOT NULL DEFAULT 0,
    who TEXT NOT NULL,
    moment TEXT NOT NULL
);
CREATE INDEX moves_product ON moves (product_id, id);
CREATE TABLE suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL DEFAULT '',
    lead_days INTEGER NOT NULL DEFAULT 7
);
CREATE TABLE purchases (
    id INTEGER PRIMARY KEY,
    supplier_id INTEGER NOT NULL REFERENCES suppliers (id),
    status TEXT NOT NULL CHECK (status IN ('draft', 'sent', 'received', 'cancelled')),
    day TEXT NOT NULL,
    expected TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL
);
CREATE TABLE purchase_lines (
    id INTEGER PRIMARY KEY,
    purchase_id INTEGER NOT NULL REFERENCES purchases (id),
    product_id INTEGER NOT NULL REFERENCES products (id),
    count INTEGER NOT NULL CHECK (count > 0),
    received INTEGER NOT NULL DEFAULT 0,
    cost INTEGER NOT NULL CHECK (cost >= 0),
    UNIQUE (purchase_id, product_id)
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    status TEXT NOT NULL CHECK (status IN ('draft', 'confirmed', 'shipped', 'cancelled')),
    day TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL
);
CREATE INDEX orders_customer ON orders (customer_id, id);
CREATE TABLE order_lines (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders (id),
    product_id INTEGER NOT NULL REFERENCES products (id),
    count INTEGER NOT NULL CHECK (count > 0),
    price INTEGER NOT NULL,
    discount INTEGER NOT NULL DEFAULT 0,
    vat INTEGER NOT NULL,
    cost INTEGER NOT NULL DEFAULT 0,
    UNIQUE (order_id, product_id)
);
CREATE TABLE invoices (
    id INTEGER PRIMARY KEY,
    number TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL REFERENCES orders (id),
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    kind TEXT NOT NULL CHECK (kind IN ('invoice', 'credit')),
    credits INTEGER REFERENCES invoices (id),
    day TEXT NOT NULL,
    due TEXT NOT NULL,
    net INTEGER NOT NULL,
    vat INTEGER NOT NULL,
    total INTEGER NOT NULL,
    reminders INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX invoices_customer ON invoices (customer_id, id);
CREATE TABLE payments (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES invoices (id),
    day TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount <> 0),
    method TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL
);
CREATE INDEX payments_invoice ON payments (invoice_id);
