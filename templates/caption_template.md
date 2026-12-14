# Caption template

The generator writes captions automatically. This skeleton is for the case where a human
rewrites one by hand; fill every bracket, delete nothing, and update
`result.json.figures[].caption.en` to match so the caption check still passes.

## English

**(Panel label).** [What is plotted] in [measure name] ([unit]) across [n groups / over time /
against predictor]. [Mark meanings: box = median and interquartile range; whiskers = 1.5 × IQR;
points = individual observations / line = OLS fit; band = 95 % confidence band for the mean
response]. n = [n] [observations / complete pairs]; [k] [rows lacked a value in an analysed
column and were excluded pairwise / exact duplicate rows were retained]. [Error bars: half IQR /
SD / SEM / 95 % CI, computed on n = …]. [Test] gave [statistic]([df]) = [value], p = [value],
[effect size]. [Multiple comparisons were adjusted with Holm-Bonferroni over k comparisons.]
Export: [SVG] + [PNG] at [300] dpi, [width] mm canvas. Source: [file].

## 中文

**（面板编号）。** [图中展示什么]：以 [测度名]（[单位]）为纵轴，按 [分组变量/时间/预测变量]
展示。[标记含义：箱体为四分位距，须线为 1.5 倍 IQR，散点为个体观测值 / 实线为最小二乘拟合，
阴影带为均值响应的 95% 置信带]。n = [样本量]；[缺失单元按成对剔除处理，未作插补 / 保留重复行]。
[误差线：半个四分位距 / 标准差 / 标准误 / 95% 置信区间]。统计检验为 [检验名]，[统计量]([自由度])
= [数值]，p = [数值]，[效应量]。[多重比较采用 Holm-Bonferroni 校正，共 k 次比较。]
导出：[SVG] + [PNG]，[300] dpi，画布宽 [宽度] mm。数据来源：[文件名]。

## Checklist

- [ ] names the plotted variable and its unit
- [ ] states n
- [ ] explains every encoding channel used (x, y, colour, shape, size)
- [ ] defines the error bar or band explicitly
- [ ] names the test and reports a real p-value
- [ ] states how missing / duplicate / outlying values were handled
- [ ] states the export format, dpi and physical width
- [ ] can be understood without reading the body text
