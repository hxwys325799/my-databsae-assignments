-- ============================================================
-- 视图：营养统计 + 销量排行
-- 应用层只读查询视图，业务规则集中在数据库。
-- ============================================================

USE canteen_nutrition;

-- 1. 菜品营养视图：每个在售菜品每份的营养成分
CREATE OR REPLACE VIEW v_dish_nutrition AS
SELECT
  d.dish_id,
  d.dish_name,
  c.category_id,
  c.category_name,
  d.unit,
  d.calories_kcal,
  d.protein_g,
  d.fat_g,
  d.carbohydrate_g,
  d.sodium_mg
FROM dish AS d
JOIN dish_category AS c ON c.category_id = d.category_id
WHERE d.is_active = 1;

-- 2. 套餐营养视图：按套餐搭配数量汇总各组成菜品的营养
CREATE OR REPLACE VIEW v_combo_nutrition AS
SELECT
  cb.combo_id,
  cb.combo_name,
  cb.combo_price,
  cb.description,
  COUNT(ci.dish_id) AS dish_kinds,
  COALESCE(SUM(ci.quantity), 0) AS total_servings,
  ROUND(COALESCE(SUM(ci.quantity * d.calories_kcal), 0), 1) AS calories_kcal,
  ROUND(COALESCE(SUM(ci.quantity * d.protein_g), 0), 1) AS protein_g,
  ROUND(COALESCE(SUM(ci.quantity * d.fat_g), 0), 1) AS fat_g,
  ROUND(COALESCE(SUM(ci.quantity * d.carbohydrate_g), 0), 1) AS carbohydrate_g,
  ROUND(COALESCE(SUM(ci.quantity * d.sodium_mg), 0), 1) AS sodium_mg
FROM combo AS cb
LEFT JOIN combo_item AS ci ON ci.combo_id = cb.combo_id
LEFT JOIN dish AS d ON d.dish_id = ci.dish_id
WHERE cb.is_active = 1
GROUP BY cb.combo_id, cb.combo_name, cb.combo_price, cb.description;

-- 3. 分类营养视图：在售菜品按分类统计每份平均营养
CREATE OR REPLACE VIEW v_nutrition_by_category AS
SELECT
  c.category_id,
  c.category_name,
  COUNT(d.dish_id) AS dish_count,
  ROUND(AVG(d.calories_kcal), 1) AS avg_calories_kcal,
  ROUND(AVG(d.protein_g), 1) AS avg_protein_g,
  ROUND(AVG(d.fat_g), 1) AS avg_fat_g,
  ROUND(AVG(d.carbohydrate_g), 1) AS avg_carbohydrate_g,
  ROUND(AVG(d.sodium_mg), 1) AS avg_sodium_mg
FROM dish_category AS c
JOIN dish AS d ON d.category_id = c.category_id
WHERE d.is_active = 1
GROUP BY c.category_id, c.category_name;

-- 4. 菜品销量基础视图：
--    total_qty = 单点数量 + 该菜品作为套餐组成菜品的售出份数
CREATE OR REPLACE VIEW v_dish_sales AS
SELECT
  d.dish_id,
  d.dish_name,
  c.category_name,
  COALESCE(sd.direct_qty, 0) AS direct_qty,
  COALESCE(sc.combo_qty, 0) AS combo_qty,
  COALESCE(sd.direct_qty, 0) + COALESCE(sc.combo_qty, 0) AS total_qty,
  COALESCE(sd.direct_revenue, 0.00) AS direct_revenue
FROM dish AS d
JOIN dish_category AS c ON c.category_id = d.category_id
LEFT JOIN (
  SELECT dish_id,
         SUM(quantity) AS direct_qty,
         SUM(quantity * unit_price) AS direct_revenue
  FROM order_item
  WHERE item_type = 'DISH'
  GROUP BY dish_id
) AS sd ON sd.dish_id = d.dish_id
LEFT JOIN (
  SELECT ci.dish_id,
         SUM(oi.quantity * ci.quantity) AS combo_qty
  FROM order_item AS oi
  JOIN combo_item AS ci
    ON ci.combo_id = oi.combo_id
  WHERE oi.item_type = 'COMBO'
  GROUP BY ci.dish_id
) AS sc ON sc.dish_id = d.dish_id
WHERE d.is_active = 1;

-- 5. 菜品销量排行视图：仅统计有销量的在售菜品，使用 DENSE_RANK 处理并列
CREATE OR REPLACE VIEW v_dish_sales_ranking AS
SELECT
  s.dish_id,
  s.dish_name,
  s.category_name,
  s.direct_qty,
  s.combo_qty,
  s.total_qty,
  s.direct_revenue,
  DENSE_RANK() OVER (ORDER BY s.total_qty DESC) AS sales_rank
FROM v_dish_sales AS s
WHERE s.total_qty > 0;

-- 6. 套餐销量排行视图：售出套餐份数、销售额、名次
CREATE OR REPLACE VIEW v_combo_sales_ranking AS
SELECT
  t.combo_id,
  t.combo_name,
  t.combo_price,
  t.total_qty,
  t.sales_amount,
  DENSE_RANK() OVER (ORDER BY t.total_qty DESC) AS sales_rank
FROM (
  SELECT
    cb.combo_id,
    cb.combo_name,
    cb.combo_price,
    COALESCE(SUM(oi.quantity), 0) AS total_qty,
    COALESCE(SUM(oi.quantity * oi.unit_price), 0.00) AS sales_amount
  FROM combo AS cb
  LEFT JOIN order_item AS oi
    ON oi.combo_id = cb.combo_id AND oi.item_type = 'COMBO'
  WHERE cb.is_active = 1
  GROUP BY cb.combo_id, cb.combo_name, cb.combo_price
) AS t
WHERE t.total_qty > 0;
