-- Run once after starting the app with SEED_LOCAL_TEST_ACCOUNTS=1.
-- This read-only view exposes the employee identity fields from the app's
-- canonical users/departments tables; it avoids duplicating user records.
CREATE VIEW employee_directory AS
SELECT
    u.employee_id,
    u.name AS employee_name,
    COALESCE(d.name, 'Organization-wide') AS employee_department,
    u.designation AS employee_designation,
    u.email,
    u.role
FROM users AS u
LEFT JOIN departments AS d ON d.id = u.department_id
WHERE u.employee_id <> '';

-- Example query:
-- SELECT employee_id, employee_name, employee_department, employee_designation
-- FROM employee_directory ORDER BY employee_department, employee_name;
