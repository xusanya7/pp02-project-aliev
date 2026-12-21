WITH monthly_orders AS (
    SELECT s.product_id, count(DISTINCT o.order_id) AS order_count
    FROM public.stock_items AS s
    JOIN public.order_items AS i USING (stock_item_id)
    JOIN public.orders AS o USING (order_id)
    WHERE o.status <> 'cancelled'
      AND o.order_date >= date_trunc('month', CURRENT_DATE) - INTERVAL '1 month'
      AND o.order_date < date_trunc('month', CURRENT_DATE)
    GROUP BY s.product_id
)
SELECT p.product_id, p.product_name, c.category_name, p.manufacturer,
       p.composition, min(s.current_price) AS base_price, p.image_name,
       coalesce(sum(s.available_quantity), 0) AS quantity,
       coalesce(m.order_count, 0) AS recent_orders
FROM public.products AS p
JOIN public.categories AS c USING (category_id)
LEFT JOIN public.stock_items AS s USING (product_id)
LEFT JOIN monthly_orders AS m ON m.product_id = p.product_id
GROUP BY p.product_id, c.category_name, m.order_count
ORDER BY p.product_id;
