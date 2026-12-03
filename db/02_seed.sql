-- Deterministic fake data for a fictitious wholesale distributor.
-- setseed fixes the sequence of random() values, so every fresh database gets the same rows.

SELECT setseed(0.42);

-- 10 sales reps, two per region.
INSERT INTO sales_reps (first_name, last_name, email, region, hire_date)
SELECT r.first_name,
       r.last_name,
       lower(r.first_name || '.' || r.last_name) || '@example.com',
       (ARRAY['Andalusia', 'Basque Country', 'Catalonia', 'Madrid', 'Valencia'])[(r.n - 1) % 5 + 1],
       DATE '2018-01-01' + floor(random() * 1800)::int
FROM unnest(
         ARRAY['Laura', 'Javier', 'Marta', 'Sergio', 'Elena', 'David', 'Lucia', 'Pablo', 'Carmen', 'Andres'],
         ARRAY['Vidal', 'Moreno', 'Castillo', 'Navarro', 'Romero', 'Ortega', 'Serrano', 'Delgado', 'Molina', 'Rubio']
     ) WITH ORDINALITY AS r (first_name, last_name, n)
ORDER BY r.n;
-- Rep ids 1-5 cover regions 1-5, and so do rep ids 6-10.

-- 200 customers. Each is served by one of the two reps of its region.
WITH places (k, region_idx, city) AS (
    VALUES (1, 1, 'Seville'), (2, 1, 'Malaga'), (3, 1, 'Granada'),
           (4, 2, 'Bilbao'), (5, 2, 'San Sebastian'),
           (6, 3, 'Barcelona'), (7, 3, 'Girona'), (8, 3, 'Tarragona'),
           (9, 4, 'Madrid'), (10, 4, 'Alcala de Henares'),
           (11, 5, 'Valencia'), (12, 5, 'Alicante')
),
draws AS (
    SELECT g AS n,
           1 + floor(random() * 12)::int AS k,
           random() AS r_segment,
           random() AS r_rep,
           1 + floor(random() * 20)::int AS name_idx,
           floor(random() * 730)::int AS days
    FROM generate_series(1, 200) AS g
),
customer_rows AS (
    SELECT d.n,
           CASE WHEN d.r_segment < 0.50 THEN 'HoReCa'
                WHEN d.r_segment < 0.85 THEN 'Retail'
                ELSE 'Institutional' END AS segment,
           p.region_idx,
           p.city,
           d.r_rep,
           d.name_idx,
           d.days
    FROM draws AS d
    JOIN places AS p USING (k)
)
INSERT INTO customers (name, segment, region, city, sales_rep_id, created_at)
SELECT CASE segment WHEN 'HoReCa' THEN 'Restaurante '
                    WHEN 'Retail' THEN 'Supermercado '
                    ELSE 'Residencia ' END
       || (ARRAY['El Olivo', 'La Huerta', 'Sol y Mar', 'El Puerto', 'La Plaza',
                 'Los Arcos', 'El Molino', 'La Brisa', 'San Roque', 'El Faro',
                 'La Fuente', 'Las Palmas', 'El Mirador', 'La Estrella', 'Los Pinos',
                 'El Roble', 'La Ribera', 'El Rincon', 'La Alameda', 'El Parque'])[name_idx]
       || ' ' || city,
       segment,
       (ARRAY['Andalusia', 'Basque Country', 'Catalonia', 'Madrid', 'Valencia'])[region_idx],
       city,
       region_idx + CASE WHEN r_rep < 0.5 THEN 0 ELSE 5 END,
       DATE '2022-01-01' + days
FROM customer_rows
ORDER BY n;

-- 100 products: 5 categories x 5 items x 4 pack sizes.
WITH catalog (c, code, category, items) AS (
    VALUES (1, 'BEV', 'Beverages',
            ARRAY['Mineral Water', 'Orange Juice', 'Cola', 'Lager Beer', 'Red Wine']),
           (2, 'DAI', 'Dairy',
            ARRAY['Whole Milk', 'Natural Yogurt', 'Butter', 'Manchego Cheese', 'Cooking Cream']),
           (3, 'DRY', 'Dry Goods',
            ARRAY['Olive Oil', 'Rice', 'Pasta', 'Chickpeas', 'Tomato Sauce']),
           (4, 'FRZ', 'Frozen',
            ARRAY['Frozen Prawns', 'Ice Cream', 'Frozen Peas', 'Croquettes', 'Pizza Base']),
           (5, 'CLN', 'Cleaning Supplies',
            ARRAY['Dish Soap', 'Bleach', 'Floor Cleaner', 'Paper Towels', 'Trash Bags'])
),
packs (p, label, multiplier) AS (
    VALUES (1, 'Single', 1.0), (2, 'Pack of 6', 5.5), (3, 'Pack of 12', 10.5), (4, 'Case of 24', 20.0)
),
base_prices AS (
    -- One base price per item, so larger packs are always more expensive.
    SELECT c, i, round((1 + random() * 14)::numeric, 2) AS base_price
    FROM catalog CROSS JOIN generate_series(1, 5) AS i
    ORDER BY c, i
),
priced AS (
    SELECT cat.c, cat.code, cat.category, cat.items[b.i] AS item, b.i,
           pk.p, pk.label, round(b.base_price * pk.multiplier, 2) AS unit_price
    FROM base_prices AS b
    JOIN catalog AS cat USING (c)
    CROSS JOIN packs AS pk
    ORDER BY cat.c, b.i, pk.p
)
INSERT INTO products (sku, name, category, unit_price, unit_cost)
SELECT code || '-' || i || p,
       item || ' (' || label || ')',
       category,
       unit_price,
       round(unit_price * (0.55 + random() * 0.30)::numeric, 2)
FROM priced
ORDER BY c, i, p;

-- 2,000 orders over 2024-2025, placed through each customer's sales rep.
-- Order ids follow the order date.
WITH draws AS (
    SELECT g AS n,
           1 + floor(random() * 200)::int AS customer_id,
           DATE '2024-01-01' + floor(random() * 731)::int AS order_date,
           random() AS r_status
    FROM generate_series(1, 2000) AS g
)
INSERT INTO orders (customer_id, sales_rep_id, order_date, status)
SELECT d.customer_id,
       c.sales_rep_id,
       d.order_date,
       CASE WHEN d.r_status < 0.05 THEN 'cancelled'
            WHEN d.order_date >= DATE '2025-12-20' THEN 'pending'
            WHEN d.order_date >= DATE '2025-12-10' THEN 'shipped'
            ELSE 'delivered' END
FROM draws AS d
JOIN customers AS c USING (customer_id)
ORDER BY d.order_date, d.n;

-- 1-5 distinct products per order. 20% of lines get a 10% discount on the list price.
INSERT INTO order_items (order_id, product_id, quantity, unit_price)
SELECT o.order_id,
       p.product_id,
       1 + floor(random() * 20)::int,
       round(p.unit_price * CASE WHEN random() < 0.2 THEN 0.90 ELSE 1.00 END, 2)
FROM orders AS o
CROSS JOIN LATERAL (
    -- Referencing o.order_id makes this subquery run once per order instead of once overall.
    SELECT pr.product_id, pr.unit_price
    FROM products AS pr
    WHERE o.order_id IS NOT NULL
    ORDER BY random()
    LIMIT 1 + floor(random() * 5)::int
) AS p
ORDER BY o.order_id, p.product_id;
