-- ============================================================
-- 触发器：订单明细写入后自动扣减库存
-- 单点菜品：直接扣减该菜品库存。
-- 套餐：按套餐搭配数量展开，扣减每个组成菜品的库存。
-- 若库存不足，UPDATE 将触发 chk_dish_stock_nonnegative 约束，
-- 整个订单明细语句失败并回滚。
-- ============================================================

USE canteen_nutrition;

DROP TRIGGER IF EXISTS trg_order_item_deduct_stock;

DELIMITER $$
CREATE TRIGGER trg_order_item_deduct_stock
AFTER INSERT ON order_item
FOR EACH ROW
BEGIN
  IF NEW.item_type = 'DISH' THEN
    UPDATE dish
       SET stock_quantity = stock_quantity - NEW.quantity
     WHERE dish_id = NEW.dish_id;
  ELSEIF NEW.item_type = 'COMBO' THEN
    UPDATE dish AS d
      JOIN combo_item AS ci ON ci.dish_id = d.dish_id
       SET d.stock_quantity = d.stock_quantity - NEW.quantity * ci.quantity
     WHERE ci.combo_id = NEW.combo_id;
  END IF;
END$$
DELIMITER ;
