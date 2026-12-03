-- Schema for a fictitious wholesale food and beverage distributor in Spain.

CREATE TABLE sales_reps (
    sales_rep_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    first_name   text NOT NULL,
    last_name    text NOT NULL,
    email        text NOT NULL UNIQUE,
    region       text NOT NULL CHECK (region IN
                     ('Andalusia', 'Basque Country', 'Catalonia', 'Madrid', 'Valencia')),
    hire_date    date NOT NULL
);

CREATE TABLE customers (
    customer_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         text NOT NULL,
    segment      text NOT NULL CHECK (segment IN ('HoReCa', 'Retail', 'Institutional')),
    region       text NOT NULL CHECK (region IN
                     ('Andalusia', 'Basque Country', 'Catalonia', 'Madrid', 'Valencia')),
    city         text NOT NULL,
    sales_rep_id integer NOT NULL REFERENCES sales_reps (sales_rep_id),
    created_at   date NOT NULL
);

CREATE TABLE products (
    product_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku        text NOT NULL UNIQUE,
    name       text NOT NULL,
    category   text NOT NULL CHECK (category IN
                   ('Beverages', 'Dairy', 'Dry Goods', 'Frozen', 'Cleaning Supplies')),
    unit_price numeric(10, 2) NOT NULL CHECK (unit_price > 0),
    unit_cost  numeric(10, 2) NOT NULL CHECK (unit_cost > 0 AND unit_cost <= unit_price)
);

CREATE TABLE orders (
    order_id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id  integer NOT NULL REFERENCES customers (customer_id),
    sales_rep_id integer NOT NULL REFERENCES sales_reps (sales_rep_id),
    order_date   date NOT NULL CHECK (order_date >= DATE '2024-01-01'),
    status       text NOT NULL CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled'))
);

CREATE TABLE order_items (
    order_id   integer NOT NULL REFERENCES orders (order_id),
    product_id integer NOT NULL REFERENCES products (product_id),
    quantity   integer NOT NULL CHECK (quantity > 0),
    -- Price charged at the time of the order, which may differ from the list price.
    unit_price numeric(10, 2) NOT NULL CHECK (unit_price > 0),
    PRIMARY KEY (order_id, product_id)
);

CREATE INDEX ON customers (sales_rep_id);
CREATE INDEX ON orders (customer_id);
CREATE INDEX ON orders (sales_rep_id);
CREATE INDEX ON orders (order_date);
CREATE INDEX ON order_items (product_id);
