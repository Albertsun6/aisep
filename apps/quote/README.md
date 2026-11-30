# 报价审批小应用

算一张报价要几级审批：超过 100000 元（不含等于）进二级审批。只用 Python 标准库（≥ 3.12），只听 `127.0.0.1`，不存数据，页面上的示例数据是编的。

```bash
cd apps/quote
python3 quote.py            # http://127.0.0.1:8780
python3 -m unittest         # 测试
```

| 地址 | 返回 |
|---|---|
| `/` | 网页：输入金额看级别 |
| `/level?amount=100001` | `{"amount", "level", "label"}`；金额不合法返回 400 |
| `/version` | `{"version", "commit"}`；提交号取环境变量 `QUOTE_COMMIT`，由部署脚本传入，没传就是 `unknown` |
| `/health` | `{"status": "ok"}` |

它是全生命周期主线（`docs/lifecycle.md`）的载体。发布单元的 `packageUrl` 写法：`pkg:github/<所有者>/<仓库>@<40 位提交>#apps/quote`。
