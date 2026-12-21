-- Run on the imported teaching database. The transaction is rolled back.
BEGIN;

DO $verify$
DECLARE
    actual_counts integer[];
BEGIN
    SELECT ARRAY[
        (SELECT count(*)::integer FROM public.categories),
        (SELECT count(*)::integer FROM public.variants),
        (SELECT count(*)::integer FROM public.roles),
        (SELECT count(*)::integer FROM public.products),
        (SELECT count(*)::integer FROM public.stock_items),
        (SELECT count(*)::integer FROM public.users),
        (SELECT count(*)::integer FROM public.orders),
        (SELECT count(*)::integer FROM public.order_items)
    ] INTO actual_counts;
    IF actual_counts IS DISTINCT FROM ARRAY[4,12,3,31,93,20,15,30] THEN
        RAISE EXCEPTION 'Unexpected imported row counts: %', actual_counts;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.order_items JOIN public.stock_items USING (stock_item_id)
        WHERE order_id = 3 AND unit_price <> current_price
    ) THEN
        RAISE EXCEPTION 'Order 3 must retain a historical price.';
    END IF;

    BEGIN
        UPDATE public.stock_items SET available_quantity = -1 WHERE stock_item_id = 1;
        RAISE EXCEPTION 'CHECK accepted a negative stock quantity.';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'CHECK correctly rejected the negative stock quantity (23514).';
    END;

    BEGIN
        UPDATE public.users
        SET login = (SELECT login FROM public.users WHERE user_id = 1)
        WHERE user_id = 2;
        RAISE EXCEPTION 'UNIQUE accepted a duplicate login.';
    EXCEPTION WHEN unique_violation THEN
        RAISE NOTICE 'UNIQUE correctly rejected the duplicate login (23505).';
    END;

    BEGIN
        UPDATE public.orders SET user_id = -1 WHERE order_id = 1;
        RAISE EXCEPTION 'FK accepted an unknown user.';
    EXCEPTION WHEN foreign_key_violation THEN
        RAISE NOTICE 'FK correctly rejected the unknown user (23503).';
    END;
END;
$verify$;

ROLLBACK;
