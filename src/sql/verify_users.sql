SELECT a.attname AS field, a.atttypid::regtype AS type,
       pg_get_constraintdef(c.oid) AS rule
FROM pg_attribute a LEFT JOIN pg_constraint c
  ON c.conrelid=a.attrelid AND a.attnum=ANY(c.conkey)
 AND c.contype IN ('p','f','u')
WHERE a.attrelid='public.users'::regclass
  AND a.attname IN ('user_id','login','role_id',
                    'first_name','last_name','middle_name')
ORDER BY a.attnum;

SELECT user_id, login, last_name, first_name,
       middle_name, role_id
FROM users ORDER BY user_id;

SELECT * FROM roles ORDER BY role_id;

SELECT count(*) AS total,
       count(DISTINCT login) AS unique_logins
FROM users;

SELECT u.role_id, count(*) AS profiles,
 count(*) FILTER (WHERE btrim(login) <> ''
   AND btrim(last_name) <> '' AND btrim(first_name) <> ''
   AND r.role_id IS NOT NULL) AS ready,
 count(middle_name) AS patronymics
FROM users u LEFT JOIN roles r USING (role_id)
GROUP BY u.role_id ORDER BY u.role_id;
