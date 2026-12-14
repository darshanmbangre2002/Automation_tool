-- AutoTestAI MySQL / MariaDB Initialization Script (XAMPP phpMyAdmin)
-- 1. Replace REPLACE_WITH_STRONG_PASSWORD with a strong password before running.
-- 2. Run this once in phpMyAdmin (SQL tab) as an admin user.
-- 3. Set DATABASE_URL and TEST_DATABASE_URL in .env using that password.

CREATE DATABASE IF NOT EXISTS `autotestai`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE DATABASE IF NOT EXISTS `autotestai_test`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'autotestai'@'127.0.0.1'
  IDENTIFIED BY 'REPLACE_WITH_STRONG_PASSWORD';

CREATE USER IF NOT EXISTS 'autotestai'@'localhost'
  IDENTIFIED BY 'REPLACE_WITH_STRONG_PASSWORD';

GRANT ALL PRIVILEGES ON `autotestai`.* TO 'autotestai'@'127.0.0.1';
GRANT ALL PRIVILEGES ON `autotestai`.* TO 'autotestai'@'localhost';

GRANT ALL PRIVILEGES ON `autotestai_test`.* TO 'autotestai'@'127.0.0.1';
GRANT ALL PRIVILEGES ON `autotestai_test`.* TO 'autotestai'@'localhost';

FLUSH PRIVILEGES;
