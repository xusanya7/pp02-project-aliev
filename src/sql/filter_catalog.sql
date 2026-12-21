WITH monthly_orders AS (
    SELECT s.product_id, count(DISTINCT o.order_id) AS order_count
    FROM public.stock_items AS s
    JOIN public.order_items AS i USING (stock_item_id)
    JOIN public.orders AS o USING (order_id)
    WHERE o.status <> 'cancelled'
      AND o.order_date >= date_trunc('month', CURRENT_DATE) - INTERVAL '1 month'
      AND o.order_date < date_trunc('month', CURRENT_DATE)
    GROUP BY s.product_id
), catalog AS (
    SELECT p.product_id, p.product_name, c.category_name, p.manufacturer,
           p.composition, min(s.current_price) AS base_price, p.image_name,
           coalesce(sum(s.available_quantity), 0) AS quantity,
           coalesce(m.order_count, 0) AS recent_orders
    FROM public.products AS p
    JOIN public.categories AS c USING (category_id)
    LEFT JOIN public.stock_items AS s USING (product_id)
    LEFT JOIN monthly_orders AS m ON m.product_id = p.product_id
    WHERE (%(category)s::text IS NULL OR c.category_name = %(category)s)
      AND (%(manufacturer)s::text IS NULL OR p.manufacturer = %(manufacturer)s)
      -- Сравнение unicode сохраняет поиск без учёта регистра для кириллицы.
      AND (p.product_name COLLATE "unicode" ILIKE %(pattern)s ESCAPE '!'
           OR coalesce(p.description, '') COLLATE "unicode" ILIKE %(pattern)s ESCAPE '!')
    GROUP BY p.product_id, c.category_name, m.order_count
), priced AS (
    SELECT catalog.*,
           round(base_price * (1 - CASE WHEN recent_orders = 0 THEN %(discount)s ELSE 0 END / 100.0), 2) AS final_price
    FROM catalog
)
SELECT product_id, product_name, category_name, manufacturer, composition,
       base_price, image_name, quantity, recent_orders
FROM priced
ORDER BY CASE WHEN %(sort)s = 1 THEN final_price END ASC NULLS LAST,
         CASE WHEN %(sort)s = 2 THEN final_price END DESC NULLS LAST,
         CASE WHEN %(sort)s = 3 THEN product_name COLLATE "unicode" END,
         product_id;
