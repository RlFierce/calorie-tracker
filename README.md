# calorie-tracker · 卡路里登记

个人系统里的**业务系统层独立系统**，与物资管理并列。职责只有一条链：

```
食物条目（食材 + 档位 + 做法）  →  查食物成分表  →  克数  →  热量
```

不管条目是从餐照识别来的、从文字录入来的，还是从录入与解析分发的 `meal` 事件来的，
走到这里都是同一套查表与折算。它与物资管理**只共用食物主数据一张表**，不互相调用。

## 三条口径

1. **不猜克数。** 识别层只给 `less / normal / more` 三档，克数由 `ct/portion.py` 按基准折算。
   人明说了克数就用人给的，基准不覆盖事实。
2. **油按「菜」算，不按「条目」算。** 西红柿炒蛋拆成西红柿 + 鸡蛋两条，油只有一次。
   条目带 `dish`，同组只加一次油，并在结果里写明「含本菜烹调油约 Xg」。
3. **生重 ≠ 熟重。** 成分表里「黑米 341 kcal」「粉条 338 kcal」是生/干重。
   一碗紫米饭只要 50g 生米，拿 150g 生米去乘会高三倍。这类条目先乘 `DRY_TO_COOKED` 系数。

## 用

```bash
cd ~/Developer/calorie-tracker
.venv/bin/python -m ct.cli photo 午餐.jpg        # 照片 → 条目 → 热量
.venv/bin/python -m ct.cli photo 午餐.jpg --save # 同上并落库
.venv/bin/python -m ct.cli meal --entries '[{"dish":"米饭","name":"米饭","portion":"normal","cook":"蒸"}]'
.venv/bin/python -m ct.cli match 牛奶            # 单查一个食材，看匹配到哪条
```

`photo` 需要 `LLM_API_KEY` / `LLM_BASE_URL`（写在项目根 `.env` 或环境变量里）。
没配就只能用 `meal` 手工喂条目。

视觉模型可给备选链：`LLM_VISION_MODEL`（主，默认 `glm-4v-flash`）+ `LLM_VISION_FALLBACKS`（逗号分隔）。
主模型 429（免费池限流，code 1305）或回了「看得清但一道菜都没有」时顺着链换下一个；全挂才报错，原因逐个带上。
网关调用时继承 `family-hub/.env`，那边已有 `glm-4.6v-flash → glm-4.1v-thinking-flash → glm-4v-flash` 这条链。

## 数据

`data/food_composition_full.csv` —— 中国食物成分表第 6 版，1677 条 / 36 字段 / 16 个一级分类。
来源 `github.com/Sanotsu/china-food-composition-data` 的 `_fixed` 版（原书野生蔬菜类 kcal/kJ 两列印反已矫正）。
`foodCode` 唯一，**匹配以它为准**，名字会重（「栗子［板栗］」5 条）。

已知缺口（处理方式见 `ct/foods.py` 注释）：

- 19 条植物油 + 7 条动物油脂的 `energyKCal` 整列为空 → 按标准值补，标记 `imputed`，结果里会说明
- 20 组重名 → 按「代表值 > 鲜 > 普通 > 加工品」排序取默认，并写明「另有 N 条同名」
- 高频易错词（西红柿 / 番茄 / 香蕉 / 牛奶）走 `PINNED` 小表钉死，不放任算法挑
- 成分表没有的：血肠、玉米饼、包子、饺子、可乐等 → **不硬凑，标未计入**

## 不存结论

`meal_items` 里没有热量列。`grams` 只在人明说时才写，档位折算值不落库。
热量每次现算：折算表改了、成分表换版了，历史记录自动跟着变。
存下「620 大卡」那一刻，就再也没人说得清那是按哪版参数算的。

## 测试

```bash
.venv/bin/python -m pytest tests/ -q --basetemp=.pt
```

`--basetemp` 是给沙箱环境用的（pytest 默认临时目录在受限环境里会 EEXIST），本机正常跑可省。
