# 校园食堂菜品营养与订单管理系统

> 数据库技术期末实验大作业 · 主题：**校园食堂菜品营养与订单管理系统**  
> 技术栈：**MySQL + Python + 原生 HTML/CSS/JavaScript（简单前端）**

“青禾食堂”是一套面向校园食堂档口的轻量级管理原型：管理员可以维护菜品与套餐，同学可以点餐下单，系统在同一个数据库事务内完成订单写入和库存扣减，并通过数据库视图实时给出销量排行与营养统计。

![数据总览](docs/screenshots/dashboard.png)

## 一、功能清单

| 模块 | 页面 / 接口 | 已实现能力 |
|---|---|---|
| 菜品管理 | `菜品管理` / `/api/dishes` | 新增、编辑、按分类筛选、关键词搜索、库存预警、下架（软删除）；校验名称唯一、价格/营养非负、库存非负 |
| 套餐搭配 | `套餐搭配` / `/api/combos` | 选择至少 2 种菜品并设置份数，实时计算单品原价、套餐价、优惠金额；套餐新增/编辑/下架，营养自动加权汇总 |
| 点餐下单 | `点餐下单` / `/api/orders` | 套餐与单点统一购物车，数量步进与库存上限校验，服务端按数据库价格计价，事务提交订单 |
| 库存扣减 | `trg_order_item_deduct_stock` | 订单明细 `AFTER INSERT` 自动扣减：单点扣菜品，套餐按搭配份数展开扣各组成菜品；扣减失败整个事务回滚 |
| 销量排行 | `销量排行` / `/api/stats/sales-ranking` | 菜品销量排行（单点 + 套餐带动）、套餐销量/销售额排行，`DENSE_RANK()` 处理并列 |
| 营养统计 | `营养统计` / `/api/stats/nutrition` | 每道菜每份营养、每个套餐加权营养、按菜品分类平均营养，三套只读视图 + 可切换页面 |
| 订单记录 | `订单记录` / `/api/orders` | 按时间倒序查看订单号、顾客、商品明细、件数、金额；明细保存下单时名称与单价快照 |
| 数据总览 | `数据总览` / `/api/stats/summary` | 在售菜品/套餐、累计订单/营业额、今日订单、菜品热销 Top5、库存预警、人气套餐 |

演示数据包含 **6 个分类、25 道菜品、6 款套餐、28 笔订单、79 条订单明细**。页面上的所有数字都由 MySQL 实时查询得到，没有写死在 JavaScript 中。

## 二、数据库亮点设计

### 1. 订单事务：显式事务 + 行级锁 + 原子回滚

`canteen/order_service.py::create_order` 的流程：

1. 开启事务（PyMySQL `autocommit=False`，显式 `commit/rollback`）。
2. 对订单涉及的套餐行执行 `SELECT … FOR UPDATE`，读取套餐组成。
3. 汇总单点菜品与套餐展开后的菜品需求，**按菜品编号升序**执行 `SELECT … FOR UPDATE` 锁定库存行，避免并发死锁。
4. 校验菜品存在、在售、库存充足；按数据库当前价格计算应付总额，忽略客户端传来的金额。
5. 写 `orders` 主表，再逐条写 `order_item`；`AFTER INSERT` 触发器在同一事务中扣减库存。
6. 任意步骤抛错（业务校验、触发器、CHECK 约束、并发异常）均整体回滚，不会出现“有订单没扣库存”或“扣了部分库存却没有订单”。

### 2. 触发器扣库存：单点与套餐统一处理

`database/triggers.sql`：

```sql
CREATE TRIGGER trg_order_item_deduct_stock
AFTER INSERT ON order_item
FOR EACH ROW
BEGIN
  IF NEW.item_type = 'DISH' THEN
    UPDATE dish SET stock_quantity = stock_quantity - NEW.quantity
     WHERE dish_id = NEW.dish_id;
  ELSEIF NEW.item_type = 'COMBO' THEN
    UPDATE dish AS d
      JOIN combo_item AS ci ON ci.dish_id = d.dish_id
       SET d.stock_quantity = d.stock_quantity - NEW.quantity * ci.quantity
     WHERE ci.combo_id = NEW.combo_id;
  END IF;
END
```

即使绕过应用层直接写 `order_item`，库存也会被触发器自动扣减。

### 3. 视图统计销量和营养

`database/views.sql` 共 6 个视图：

| 视图 | 作用 |
|---|---|
| `v_dish_nutrition` | 在售菜品每份营养 |
| `v_combo_nutrition` | 套餐组成菜品营养 × 搭配份数加权求和 |
| `v_nutrition_by_category` | 按分类统计每份平均热量、蛋白质、脂肪、碳水、钠 |
| `v_dish_sales` | 菜品销量基础数据：单点数量、套餐带动数量、总数量、单点销售额 |
| `v_dish_sales_ranking` | 在售菜品销量排行，`DENSE_RANK()` 并列排名 |
| `v_combo_sales_ranking` | 在售套餐销量、销售额、名次 |

A套餐卖出 1 份，会给每个组成菜品的菜品销量贡献 `套餐内数量 × 1`。例如卖出一份「元气鸡腿饭套餐」，鸡腿排、杂粮饭、西兰花各计 1 份销量。

### 4. 约束控制库存非负

`dish` 表定义 `CONSTRAINT chk_dish_stock_nonnegative CHECK (stock_quantity >= 0)`，并配合 `price > 0`、营养值非负、`quantity > 0`、订单金额非负、订单明细商品类型与引用一致性等多个 CHECK 约束。即使触发器被直接 SQL 触发导致库存扣成负数，也会触发 `ERROR 3819`，整个语句/事务回滚。数据库层是最后一道防线，应用层 `SELECT … FOR UPDATE` 提供更友好的错误提示。

## 三、技术架构

![系统总体架构](docs/diagrams/architecture.png)

- **前端**：原生 HTML5 + CSS3 + JavaScript（ES6），单页 hash 路由、`fetch` 调用 REST API，无第三方前端依赖，不需要 Node 构建。
- **应用层**：Python 3 标准库 `http.server.ThreadingHTTPServer` 提供静态资源与 JSON API；业务按菜品、套餐、订单、统计拆分为独立 service。
- **数据访问**：PyMySQL，`utf8mb4`，字典游标；事务连接 `autocommit=False`。
- **数据库**：MySQL 8.0+（本项目在 MySQL 26.7 社区版实测），InnoDB、ACID、CHECK 约束、触发器、视图、窗口函数。

## 四、数据模型

![逻辑数据模型 E-R 图](docs/diagrams/er-diagram.png)

6 张基础表满足第三范式，订单明细保存名称/单价快照：

| 表 | 说明 | 关键约束 |
|---|---|---|
| `dish_category` | 菜品分类 | `category_id` PK，`category_name` UNIQUE |
| `dish` | 菜品主数据 + 每份营养 + 库存 | `dish_name` UNIQUE，FK→分类，CHECK 库存/营养非负 |
| `combo` | 套餐 | `combo_name` UNIQUE，CHECK 套餐价 > 0 |
| `combo_item` | 套餐搭配（M:N 关系表） | 联合 PK（`combo_id`,`dish_id`），数量 ≥ 1 |
| `orders` | 订单主表 | `order_no` UNIQUE，总额 ≥ 0 |
| `order_item` | 订单明细（单点/套餐统一建模） | `item_type` ENUM，CHECK 外键二选一、数量 > 0 |

## 五、项目结构

```text
campus-canteen/
├── README.md
├── requirements.txt
├── .env.example
├── run.py                       # 启动入口
├── canteen/
│   ├── config.py                # 环境变量 / .env 配置
│   ├── db.py                    # 连接、事务上下文
│   ├── errors.py                # 统一业务异常
│   ├── validation.py            # 入参类型与范围校验
│   ├── dish_service.py          # 菜品/分类
│   ├── combo_service.py         # 套餐搭配事务
│   ├── order_service.py         # 下单事务（核心）
│   ├── stats_service.py         # 销量/营养/总览
│   └── server.py                # HTTP 服务与 REST 路由
├── static/
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   └── favicon.svg
├── database/
│   ├── schema.sql               # 建库建表 + CHECK / FK / UNIQUE
│   ├── triggers.sql             # 扣库存触发器
│   ├── views.sql                # 6 个统计视图
│   └── seed.sql                 # 演示数据（28 笔订单由触发器扣库存）
├── scripts/init_db.py           # 一键初始化（会重置数据库）
├── tests/test_system.py         # 真实 MySQL 集成测试（含并发）
└── docs/
    ├── 数据库技术期末实验大作业报告-校园食堂菜品营养与订单管理系统.docx
    ├── 数据库技术期末实验大作业答辩演示-校园食堂菜品营养与订单管理系统.pptx
    ├── diagrams/                # E-R 图、架构图
    └── screenshots/             # 系统真实运行截图
```

## 六、快速开始

### 环境要求

- Python 3.10+（开发验证：Python 3.13）
- MySQL 8.0+（开发验证：MySQL 26.7.0），已启动，端口默认 `3306`
- 一个拥有建库、建表、建触发器/视图权限的 MySQL 账号（默认 `root`）

### 1. 安装依赖

在 `campus-canteen` 目录打开终端：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux/macOS 将激活命令替换为 `source .venv/bin/activate`。

### 2. 配置数据库连接

```powershell
Copy-Item .env.example .env
```

编辑 `.env` 为本机 MySQL 账号密码（例如 `DB_PASSWORD=你的密码`）。也可直接设置同名环境变量，环境变量优先于 `.env`。**不要把真实密码提交或写进报告。**

### 3. 一键初始化数据库

```powershell
python scripts/init_db.py
```

脚本会按顺序执行 `schema.sql → triggers.sql → views.sql → seed.sql`，创建 `canteen_nutrition` 数据库。**该命令会先 `DROP DATABASE IF EXISTS canteen_nutrition`，请勿对已有生产数据执行。**  
需临时指定参数时可运行 `python scripts/init_db.py --host 127.0.0.1 --port 3306 --user root --password ""`（Windows PowerShell 空密码可省略 `--password`）。

### 4. 启动系统

```powershell
python run.py
```

浏览器打开 **http://127.0.0.1:8000**。停止服务按 `Ctrl+C`。  
可选参数：`python run.py --host 127.0.0.1 --port 8080 --db-port 3306`。

## 七、使用说明（按典型流程）

1. **菜品管理**：查看/筛选/搜索菜品；点击「新增菜品」填写基础信息、库存与每份营养；点击「编辑」可快速补货或修改价格和营养；「下架」为软删除，保留历史订单引用，被在售套餐使用的菜品不能直接下架。
2. **套餐搭配**：点击「新建套餐」，输入名称与套餐价，选择至少两种不同菜品及份数，界面实时显示单品原价合计、套餐价、节省金额；保存后卡片立即显示视图汇总的热量/蛋白质/脂肪/碳水。
3. **点餐下单**：在套餐推荐和单点菜品中选择商品加入右侧购物车，可增减数量或移除，填写顾客称呼（选填）。点击「提交订单」后服务端按数据库当前价格计价并事务提交；成功后显示订单号与实付金额，库存和榜单同步刷新。
4. **验证触发器扣库存**：点餐前后查看「菜品管理」库存；或直接执行 `SELECT dish_name, stock_quantity FROM dish WHERE dish_id IN (6,1,10);`。例如下一份「元气鸡腿饭套餐」会让鸡腿排、杂粮饭、西兰花各减少 1。
5. **验证库存非负**：可在 MySQL 中执行 `UPDATE dish SET stock_quantity = -1 WHERE dish_id = 1;`，会收到 `Check constraint 'chk_dish_stock_nonnegative' is violated.`，库存保持不变。
6. **销量排行**：切换「菜品排行 / 套餐排行」。菜品榜显示「单点 + 套餐带动」构成；套餐榜显示套餐销量和销售额。完成一笔新订单后榜单自动变化。
7. **营养统计**：切换「菜品营养 / 套餐营养 / 分类概览」，查看每份/每套/分类平均的热量、蛋白质、脂肪、碳水化合物和钠；上方统计卡随范围实时计算。
8. **订单记录**：查看订单号、顾客、商品明细、件数、金额、时间；新订单出现在最上面。

## 八、自动化测试与验证结果

测试文件：`tests/test_system.py`，使用独立测试库 `canteen_nutrition_test`，不污染演示库，结束后自动删除测试库。

```powershell
# 已配置 .env 或环境变量 DB_PORT / DB_USER / DB_PASSWORD 后
python -m unittest tests.test_system -v
```

在 MySQL 26.7.0 + Python 3.13.9 上执行结果：**8 项集成测试全部通过（OK）**。

| 测试 | 验证点 |
|---|---|
| `test_01_seed_and_read_only_endpoints` | 演示数据、健康检查（1 触发器 / 6 视图）、列表/总览/排行/营养只读接口 |
| `test_02_dish_crud_validation_and_deactivation_guard` | 菜品新增、重复名冲突、部分更新、负库存拒绝、被套餐引用不可下架、软删除 |
| `test_03_combo_crud_and_nutrition_aggregation` | 套餐高价拒绝、新增/编辑/删除、原价与优惠、营养加权计算随份数变化 |
| `test_04_order_transaction_totals_and_stock_trigger` | 混合单点+套餐订单：服务端计价忽略篡改金额；直接菜品 −2，套餐各组成菜品各 −1，无关库存不变 |
| `test_05_insufficient_stock_rolls_back_whole_order` | 订单含一件充足、一件不足时返回 409，订单数/明细数/所有库存完全回滚 |
| `test_06_database_constraints_and_trigger_failure_atomicity` | 直接 `UPDATE stock=-1` 被 CHECK 3819 拒绝；直接 SQL 插入超量订单明细触发 CHECK 失败并回滚订单与库存 |
| `test_07_views_match_base_table_statistics` | 视图与基表独立汇总逐项对账：菜品营养、套餐营养、菜品销量、套餐销量、分类概览 |
| `test_08_concurrent_orders_never_oversell` | 12 个并发请求抢购库存 5 的菜品：恰好 5 成功、7 失败（INSUFFICIENT_STOCK），最终库存 0、售出 5，无超卖/负库存 |

另外使用无界面 Microsoft Edge + Chrome DevTools Protocol 进行了真实浏览器端到端操作：菜品搜索/新增/编辑/下架、套餐创建/加菜/移除/编辑/下架、购物车增减与提交订单、下单成功弹窗、订单列表首行、销量排行与营养统计切换。**15 组 UI 检查全部通过，无未捕获 JavaScript 异常或 `console.error`。**

## 九、REST API 一览

统一响应：成功 `{"ok": true, "data": …}`；失败 `{"ok": false, "error": {"code": …, "message": …}}`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 服务、MySQL 版本、数据库、视图/触发器数量 |
| GET | `/api/categories` | 菜品分类 |
| GET / POST | `/api/dishes` | 在售菜品列表（`category_id` / `keyword` / `include_inactive`）／新增菜品 |
| GET / PUT / DELETE | `/api/dishes/{id}` | 菜品详情／部分更新／软下架 |
| GET / POST | `/api/combos` | 套餐列表（含组成与营养）／新建套餐 |
| GET / PUT / DELETE | `/api/combos/{id}` | 套餐详情／事务更新搭配／下架 |
| GET / POST | `/api/orders` | 订单列表（`limit`）／事务下单 |
| GET | `/api/orders/{id}` | 订单详情 |
| GET | `/api/stats/summary` | 首页总览、库存预警、热销/人气冠军 |
| GET | `/api/stats/sales-ranking?type=dish\|combo&limit=10` | 销量排行视图 |
| GET | `/api/stats/nutrition?type=dishes\|combos\|categories` | 营养统计视图 |

下单请求体示例：

```json
{
  "customer_name": "李同学",
  "items": [
    {"item_type": "DISH", "item_id": 6, "quantity": 1},
    {"item_type": "COMBO", "item_id": 1, "quantity": 1}
  ]
}
```

## 十、运行截图

| 菜品管理 | 套餐搭配 |
|---|---|
| ![菜品管理](docs/screenshots/dishes.png) | ![套餐搭配](docs/screenshots/combos.png) |

| 点餐下单（购物车） | 下单成功 |
|---|---|
| ![点餐下单](docs/screenshots/order-cart.png) | ![下单成功](docs/screenshots/order-success.png) |

| 销量排行（菜品） | 营养统计（套餐） |
|---|---|
| ![销量排行](docs/screenshots/sales-dish.png) | ![营养统计](docs/screenshots/nutrition-combos.png) |

更多截图见 `docs/screenshots/`：`order.png`、`orders.png`、`sales-combo.png`、`nutrition-dishes.png`、`nutrition-categories.png`。

## 十一、说明与边界

- 本系统是课程设计原型，未实现登录、支付、退款、订单取消等功能；所有写操作接口默认面向可信的校园内网/本机演示环境。若对外部署，应增加身份认证与授权、HTTPS、CSRF 防护和连接池。
- 订单明细保存下单时 `item_name`、`unit_price` 快照，保证历史订单金额不随菜单调价改变；销量排行按当前在售套餐搭配口径统计组成菜品销量，若历史套餐配置变更，需要按新搭配重新归因——更严格的财务核算可增加订单明细快照表，这是后续可扩展方向。
- 营养数据为示例估算值，仅用于系统功能演示和校园配餐参考，不构成医学或营养处方建议。
