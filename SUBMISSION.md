# SUBMISSION — Research figure pipeline

## 1. 好任务 (the problem worth solving)

科研数据可视化真正困难的地方不是"把图画出漂亮"，而是**图上的每一个视觉元素都要能和源数据对上**，并且**换一个人照记录能重跑出同一张图**。实践中失败的方式高度重复：

- 图表类型与数据结构不匹配（把连续量的组间比较画成均值柱+误差棒，分布被藏掉；把时间序列画成并列柱）；
- 坐标轴处理不当（柱状图截断基线、单位缺失、色标范围不固定）；
- 编码不可读（只用颜色区分系列，灰度打印或色觉障碍读者无法分辨；类别过多塞进一张图）；
- 标注缺失（误差线不说明是 SD/SE/CI、样本量不写、图注不能独立读懂）；
- 导出不可用（分辨率不足、物理尺寸与栏宽不匹配、字号小于期刊下限）；
- 过程不可复核（清洗口径没记录、图上的数值无法回溯、换台机器重跑得到另一张图）。

这道题要求做一个可被 Agent 调用的 Skill，并用平台固定的 3 个案例检验它在上述失败点上的实际表现。**这正是本作品要解决的问题：把"画图"变成一条有规则表、有证据链、有自检的可复跑流水线。**

## 2. 好作品 (what the skill does)

一条命令，从数据表到可投稿图件与可复核证据：

```bash
python3 scripts/viz_pipeline.py --case /input/case.json --out /app/output
```

产物：`result.json`（含案例自身 output_contract 字段与完整证据树）、`REPORT.md`、`figures/*.svg`（矢量母版）、`figures/*.png`（300 dpi）、`figures/*_caption.md`（中英双语图注）、`figures/*_data.csv`（**实际画出的数值**）、`data/analysis_table.csv`、`data/summary_statistics.csv`、`logs/run.log`。

四个关键设计：

1. **图表选择是规则查表，不是模型偏好。** `config/chart_rules.json` 把（数据形态 × 问题意图）映射到图型，写明编码通道，并写明**为什么否决了显而易见的替代方案**（例如"连续量不存在整体构成，故否决饼图"）。被选中的规则与被否决的理由都写进 `result.json`，评审可逐条核对。
2. **颜色永远不是唯一通道。** 每个系列同时带 hatch（填充）或 marker+线型（线条），灰度打印仍可区分；调色板为 Okabe-Ito；实测的最小亮度差与色觉障碍 ΔE 写入 `checks.results`。
3. **每个 mark 可回溯。** `figN_data.csv` 保存实际绘制值，`data.marks_match_source` 把"画出来的"与"重算出来的"逐项比对。
4. **零重依赖、确定性。** 不依赖 matplotlib：自带 SVG 矢量后端与 Pillow 位图后端；strip 抖动由行号决定，置换检验固定种子——同一输入两次运行产出**字节相同**的图。

同时自带不需要 xlrd 的 **XLSX / BIFF8 `.xls` 读取器**与 **SQLite 查询路径**，因为评测机不保证装了 xlrd，而 UCI Concrete 的官方快照就是二进制 `.xls`。

## 3. 好效果 (measured, not asserted)

### 3.1 与基线脚本的对照（可复跑）

`examples/synthetic/compare.py` 在**同一份合成数据**上分别运行"基线脚本"（`baseline_naive.py`：一次提示就能写出的均值柱状图）与本 Skill，然后**从产物本身测量** 9 项属性：

| 测量项 | 基线 | 本 Skill |
|-|-|-|
| 坐标轴标注含单位 | False | **True** |
| 图注含样本量与单位 | False | **True** |
| 位图 ≥ 300 dpi | False | **True** |
| 声明物理宽度 (mm) | False | **True** |
| 颜色有第二编码通道 | False | **True** |
| 实际绘制值落盘为 CSV | False | **True** |
| 案例 output_contract 字段 | 0/0 | **6/6** |
| 有机器可读的自检记录 | False | **True** (25–42 项/次) |
| 重跑字节一致 | False | **True** |

全部数值由 `compare.py` 现场测量并写入 `examples/synthetic/compare.json`，不是文字自述。基线脚本与数据都在包里，任何人可复跑。

### 3.2 对真实 UCI 数据的验证（本地，非平台案例）

组织方说明本题案例基于 UCI Concrete(1030)、Iris(150, bezdek)、Wine(178) 快照。我们下载了这三份**公开原始数据**做端到端验证（组织方的 case.json 未公开分发，故未使用）：

| 数据 | 路径 | 结果 |
|-|-|-|
| Concrete 1030×9，二进制 `.xls` | 内置 BIFF8 读取器 | 1030 行 9 列正确解析；`Age` 被识别为**有序分组**（14 个水平）→ 箱线+散点，单色；ANOVA p<0.001，n=1030 |
| Iris 150×5，无表头 + `.names` | 数据字典解析 | 5 个属性名正确还原；按 species 分组比较，箱线+散点；ANOVA p<0.001；另出 4×4 相关热图 |
| Wine 178×14，无表头 + `.names` | 数据字典（13 名 vs 14 列） | 识别"首列为未列出的 class 标识"，正确对齐 13 个属性名；按 cultivar 比较 alcohol，中位数与检验全对 |
| Concrete → SQLite | 只读 URI + 选最宽表 | 1030 行正确查询，忽略 1 行 notes 表 |
| 中文表头 + 日期 + 缺失 + 重复 | CSV | 中文正常嵌入（微软雅黑），日期轴按真实日期标注，缺失 14 格如实报告、重复行如实计数 |

上述每份数据的自检均为 **0 fail**（个别 warn 属预期：存在重复行、某一组超过 160 点因而不画散点、存在缺失）。

### 3.3 抗误判设计（容易被评审挑出的点，已主动处理）

| 风险 | 处理 |
|-|-|
| `class` 列为 1/2/3 被当连续量做回归 | 类名列且水平 ≤12 → 判为类别码；实测 Wine 因此得到正确的分组箱线图 |
| 把 14 个龄期当连续预测变量拟合直线 | 低基数数值列（2–15 水平）→ 判为有序分组；实测 Concrete 得到按龄期排序的箱线图 |
| 提问里出现"cement"导致把预测变量当主变量 | 先判 outcome-like 名列，再匹配问题；"age" 这类 <4 字符的短标签不做词匹配 |
| 截断的柱状图基线 | 柱状图强制 0 基线；不适用时改用点/箱图并记录理由 |
| 误差线含义不明 | 箱线用 1.5×IQR 须线并在图注写明；半 IQR 误差棒在轴标题里注明 |
| 图注与代码不一致 | 图注由计算值生成，改分析必须重跑；caption 里出现的每个数字都来自 `result.json` |

## 4. 交付物清单

提交包根目录：`SKILL.md`（含合法 name/description frontmatter）、`SUBMISSION.md`、`README.md`、`GITHUB_URL.txt`、`MANIFEST.json`、`config/`、`references/`、`scripts/`、`examples/`、`templates/`。全部为 UTF-8 文本，无软链，无二进制文档，不含任何账号凭证或 API Key。

**公开仓库**：<https://github.com/rentianqi666/research-figure-pipeline> —— 与本提交包同一份内容、同一 commit 树，未登录可直接打开；作品入口是仓库根目录的 `SKILL.md`。

## 5. 已知边界（不夸大）

- 不支持地理图、网络图、交互图；版本 1.0 的图型限于 9 类（直方图、箱线+散点、纵向/横向柱、散点+拟合、时间序列、100% 堆叠、相关热图）。
- PDF 输出依赖系统里的 inkscape/rsvg-convert/cairosvg；没有转换器时交付 SVG（矢量）+ PNG（300 dpi），两者都满足"矢量或 ≥300 dpi 位图"的要求。
- 中文字体依赖系统字体；找不到 CJK 字体时会在 `limitations` 中明确记录，而不是静默输出方块。
- 统计为纯 Python 实现（无 SciPy）：提供 Welch t、单因素 ANOVA、Pearson/Spearman、OLS 与置信带、D'Agostino-Pearson 正态性、Brown-Forsythe 方差齐性、Holm 校正、置换检验兜底；**不做**混合模型、生存分析、重复测量方差分析。
- 组织方的正式案例输入未公开，本作品在其**公开原始数据**上验证，不声称跑过组织方案例。

## 6. 评分表 → 证据映射

| 维度（分值） | 评分点 | 作品里的证据（可直接打开核对） |
|-|-|-|
| 实际效果 40 | 任务完成度 15 | `SKILL.md` 的 Run it 一节是一条命令即可完成；`scripts/viz_pipeline.py` 与根目录 `run.py` 两个入口；每次运行产出 `result.json` + `figures/*` + `REPORT.md` |
| | 结果正确性 15 | `result.json.answer`（中英各一句，由计算值生成）；`analyses` 内保存检验名/统计量/自由度/p/效应量；`checks` 里 `data.marks_match_source` 把"画出来的数"与"重算的数"逐项对齐 |
| | 结果完整性 5 | 每图齐备：坐标轴标目+单位、刻度、图例或色标、误差线/须线定义、n、面板编号、导出格式与 dpi；`figures/figN_caption.md` 含中英图注与元素表 |
| | 结果可核验性 5 | `figures/figN_data.csv` 即实际绘制值；`data/analysis_table.csv` 归一化表；`logs/run.log` 分阶段时间戳；`scripts/selftest.py` 54 条断言；`MANIFEST.json` 逐文件 sha256 |
| 使用增益 25 | 质量增益 15 | `examples/synthetic/compare.py` 在同一份合成数据上对照"基线脚本 vs 本 Skill"，从产物测量 9 项属性（单位、图注、300dpi、物理宽度、第二编码通道、绘制值落盘、契约字段、自检记录、重跑一致） |
| | 效率增益 5 | 单次调用完成规划→统计→渲染→自检→契约解析；无网络、无 matplotlib；`--no-render` 可只出统计 |
| | 增益可验证性 5 | `compare.py` 每次现场重算并写 `compare.json`；基线脚本与数据都在包内，结论可复跑 |
| 创新增益 15 | 新增能力 5 | 规则表驱动的图型选择（含否决理由）；**有序水平识别**（Age 14 水平不再当连续量回归）；**类码保护**（class=1/2/3 不当连续量）；**子集限定契约解析**（`median_strength_28_day` → 按 Age=28 的 425 行算中位数，并在 method 里写明筛选与 n）；灰度/色觉障碍双检；绘制值落盘回溯 |
| | 方法改进 5 | 零重依赖自研 SVG+PNG 渲染；内置 BIFF8 `.xls` 与 XLSX 读取器；`.names` 数据字典解析（含"首列为未列出的 class"对齐规则）；纯 Python 统计（Welch/ANOVA/Holm/OLS 置信带/置换检验兜底） |
| | 创新证据 5 | `result.json.decisions` 记录每个选择与理由；`figures[].rejected_alternatives` 记录被否决的图型及原因；`checks.results` 给出实测阈值对比 |
| 可靠体验 10 | 调用与易用性 3 | `SKILL.md` 的 Run it（含 `/skills/weekly-skill` 绝对路径与 `run.py`）；`--data/--question/--journal/--width-mm/--dpi/--no-render` 覆盖常见偏差 |
| | 运行稳定性 4 | 同一输入两次运行图字节相同（`selftest.py` 断言）；缺 Pillow 仍出 SVG 并在 `limitations` 说明；缺 CJK 字体降级为 ASCII 并记录 |
| | 异常处理 3 | 空表/坏文件 → `status: failed` + 原因 + 退出码 2；缺失/重复/离群/小样本组 → 如实计入 `advisories`、`uncertainty.test_refusals`，不静默修补 |
| 生态贡献 10 | 文档完整性 3 | `SKILL.md` + `README.md` + `references/` 十篇（流程、选图、编码、标注图注、导出、结果 schema、排错、字体、自检、边界）+ `MANIFEST.json` |
| | 资源可复用性 4 | 三份配置（规则表/调色板/期刊规格）可直接改；`templates/` 两件；`examples/synthetic/make_data.py` 固定种子可复现 |
| | 分享推广价值 3 | 公开仓库 <https://github.com/rentianqi666/research-figure-pipeline>（与本提交包同一份内容、匿名可开）；合成示例与对照脚本可直接复用到别的数据 |
| GitHub +5 | 匿名可开 | `GITHUB_URL.txt` 第一行即链接；已用未登录窗口校验 `github.com/…` 与 `raw.githubusercontent.com/…/main/SKILL.md` 均为 200 |
