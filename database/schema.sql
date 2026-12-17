-- ============================================================
-- 校园食堂菜品营养与订单管理系统
-- 逻辑结构：6 张基础表，InnoDB + utf8mb4
-- 注意：本脚本会重建 canteen_nutrition 数据库，请勿对生产库执行。
-- ============================================================

DROP DATABASE IF EXISTS canteen_nutrition;
CREATE DATABASE canteen_nutrition
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
USE canteen_nutrition;

-- ------------------------------------------------------------
-- 1. 菜品分类
-- ------------------------------------------------------------
CREATE TABLE dish_category (
  category_id   INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  category_name VARCHAR(30)   NOT NULL,
  sort_order    TINYINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (category_id),
  UNIQUE KEY uk_dish_category_name (category_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='菜品分类';

-- ------------------------------------------------------------
-- 2. 菜品（含每份营养数据和库存）
--    CHECK 约束在数据库层保证库存、价格和营养值合法，
--    其中 chk_dish_stock_nonnegative 是库存非负的最后一道防线。
-- ------------------------------------------------------------
CREATE TABLE dish (
  dish_id         INT UNSIGNED   NOT NULL AUTO_INCREMENT,
  dish_name       VARCHAR(60)    NOT NULL,
  category_id     INT UNSIGNED   NOT NULL,
  price           DECIMAL(6,2)   NOT NULL,
  stock_quantity  INT            NOT NULL DEFAULT 0,
  unit            VARCHAR(10)    NOT NULL DEFAULT '份',
  calories_kcal   DECIMAL(7,1)   NOT NULL DEFAULT 0,
  protein_g       DECIMAL(6,1)   NOT NULL DEFAULT 0,
  fat_g           DECIMAL(6,1)   NOT NULL DEFAULT 0,
  carbohydrate_g  DECIMAL(6,1)   NOT NULL DEFAULT 0,
  sodium_mg       DECIMAL(7,1)   NOT NULL DEFAULT 0,
  description     VARCHAR(255)   NOT NULL DEFAULT '',
  is_active       TINYINT(1)     NOT NULL DEFAULT 1,
  created_at      DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (dish_id),
  UNIQUE KEY uk_dish_name (dish_name),
  KEY idx_dish_category (category_id),
  KEY idx_dish_active_stock (is_active, stock_quantity),
  CONSTRAINT fk_dish_category
    FOREIGN KEY (category_id) REFERENCES dish_category (category_id)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  CONSTRAINT chk_dish_price CHECK (price > 0),
  CONSTRAINT chk_dish_stock_nonnegative CHECK (stock_quantity >= 0),
  CONSTRAINT chk_dish_nutrition_nonnegative CHECK (
    calories_kcal >= 0 AND protein_g >= 0 AND fat_g >= 0
    AND carbohydrate_g >= 0 AND sodium_mg >= 0
  ),
  CONSTRAINT chk_dish_active CHECK (is_active IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='菜品主数据及每份营养数据';

-- ------------------------------------------------------------
-- 3. 套餐
-- ------------------------------------------------------------
CREATE TABLE combo (
  combo_id     INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  combo_name   VARCHAR(80)   NOT NULL,
  combo_price  DECIMAL(6,2)  NOT NULL,
  description  VARCHAR(255)  NOT NULL DEFAULT '',
  is_active    TINYINT(1)    NOT NULL DEFAULT 1,
  created_at   DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (combo_id),
  UNIQUE KEY uk_combo_name (combo_name),
  CONSTRAINT chk_combo_price CHECK (combo_price > 0),
  CONSTRAINT chk_combo_active CHECK (is_active IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='套餐';

-- ------------------------------------------------------------
-- 4. 套餐搭配明细（套餐与菜品是多对多关系）
-- ------------------------------------------------------------
CREATE TABLE combo_item (
  combo_id  INT UNSIGNED        NOT NULL,
  dish_id   INT UNSIGNED        NOT NULL,
  quantity  SMALLINT UNSIGNED   NOT NULL DEFAULT 1,
  PRIMARY KEY (combo_id, dish_id),
  KEY idx_combo_item_dish (dish_id),
  CONSTRAINT fk_combo_item_combo
    FOREIGN KEY (combo_id) REFERENCES combo (combo_id)
    ON UPDATE CASCADE ON DELETE CASCADE,
  CONSTRAINT fk_combo_item_dish
    FOREIGN KEY (dish_id) REFERENCES dish (dish_id)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  CONSTRAINT chk_combo_item_quantity CHECK (quantity >= 1)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='套餐搭配明细';

-- ------------------------------------------------------------
-- 5. 订单主表（金额为下单时确认的应付总额）
-- ------------------------------------------------------------
CREATE TABLE orders (
  order_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_no      VARCHAR(32)     NOT NULL,
  customer_name VARCHAR(32)     NOT NULL DEFAULT '堂食顾客',
  total_amount  DECIMAL(10,2)   NOT NULL,
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (order_id),
  UNIQUE KEY uk_orders_order_no (order_no),
  KEY idx_orders_created_at (created_at),
  CONSTRAINT chk_orders_total_nonnegative CHECK (total_amount >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='订单主表';

-- ------------------------------------------------------------
-- 6. 订单明细（单点菜品、套餐统一建模）
--    item_type = DISH 时 dish_id 有值；COMBO 时 combo_id 有值。
--    item_name、unit_price 为下单时快照，防止后续改名/调价影响历史。
-- ------------------------------------------------------------
CREATE TABLE order_item (
  order_item_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id      BIGINT UNSIGNED NOT NULL,
  item_type     ENUM('DISH','COMBO') NOT NULL,
  dish_id       INT UNSIGNED    NULL,
  combo_id      INT UNSIGNED    NULL,
  item_name     VARCHAR(100)    NOT NULL,
  unit_price    DECIMAL(6,2)    NOT NULL,
  quantity      INT             NOT NULL,
  PRIMARY KEY (order_item_id),
  KEY idx_order_item_order (order_id),
  KEY idx_order_item_dish (dish_id),
  KEY idx_order_item_combo (combo_id),
  KEY idx_order_item_type (item_type),
  CONSTRAINT fk_order_item_order
    FOREIGN KEY (order_id) REFERENCES orders (order_id)
    ON UPDATE CASCADE ON DELETE CASCADE,
  CONSTRAINT fk_order_item_dish
    FOREIGN KEY (dish_id) REFERENCES dish (dish_id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_order_item_combo
    FOREIGN KEY (combo_id) REFERENCES combo (combo_id)
    ON DELETE RESTRICT,
  CONSTRAINT chk_order_item_quantity CHECK (quantity > 0),
  CONSTRAINT chk_order_item_price_nonnegative CHECK (unit_price >= 0),
  CONSTRAINT chk_order_item_reference CHECK (
    (item_type = 'DISH'  AND dish_id IS NOT NULL AND combo_id IS NULL)
    OR
    (item_type = 'COMBO' AND combo_id IS NOT NULL AND dish_id IS NULL)
  )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='订单明细（单点/套餐）';
