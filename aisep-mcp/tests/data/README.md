# 测试数据

`procurement-frozen/` 是 `models/procurement` 的**冻结副本**：不随 `models/procurement` 更新。它不是本仓库的真模型，gate、合并检查、模型发现与批准都只看仓库根的 `models/` 目录。

- `conftest.py` 把它放进测试仓库的 `models/procurement`；`tests/acceptance/` 里写死 procurement 数量或精确集合的验收脚本也读它。
- 测试对它的关系数、视图清单、影响分析结果等作精确断言。**要更新副本，须在同一个 PR 里改这些精确期望**；往真模型加内容不必改它。
- 现行的 `models/` 由 gate 守合规，由 `test_live_models.py` 守「能加载、每张图能画」，由 `test_impact_undeclared.py` 守「没有用到未定影响方向的关系类」（#181），不写死数量。
