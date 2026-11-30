"""报价审批小应用：只算一张报价要几级审批，不存任何数据（只用 Python 标准库，只听 127.0.0.1）。

  python3 quote.py [--port 8780]      QUOTE_COMMIT=<40 位提交> 由部署脚本传入，/version 照它返回

  GET /                  网页：输入金额看级别，另列几条编造的示例报价
  GET /level?amount=N    {"amount", "level", "label"}；金额不合法返回 400
  GET /version           {"version", "commit"}
  GET /health            {"status": "ok"}
"""
import argparse, html, json, os
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

VERSION = "1.0.0"
THRESHOLD = Decimal("100000")  # 元；超过（不含等于）进二级审批
LABELS = {1: "一级审批", 2: "二级审批"}
SAMPLES = (("示例甲公司", "8000"), ("示例乙公司", "100000"), ("示例丙公司", "100001"))  # 编造的数据


def approval_level(amount):
    """1 或 2。amount 是大于 0 的十进制数（字符串、整数或 Decimal），否则 ValueError。"""
    try:
        value = Decimal(amount)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("金额须是数字") from None
    if not value.is_finite() or value <= 0:
        raise ValueError("金额须大于 0")
    return 2 if value > THRESHOLD else 1


def page():
    rows = "".join(f"<tr><td>{html.escape(n)}</td><td>{a}</td><td>{LABELS[approval_level(a)]}</td></tr>" for n, a in SAMPLES)
    return ("<!doctype html><html lang=\"zh\"><meta charset=\"utf-8\"><title>报价审批</title><h1>报价审批</h1>"
            "<form action=\"/level\"><label>金额（元）<input name=\"amount\" inputmode=\"decimal\" required></label>"
            f"<button>看要几级审批</button></form><p>超过 {THRESHOLD} 元进二级审批。下面的示例数据是编的：</p>"
            f"<table border=\"1\"><tr><th>客户</th><th>金额</th><th>审批</th></tr>{rows}</table></html>")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/":
            return self.reply(200, page(), "text/html")
        if url.path == "/health":
            return self.reply(200, {"status": "ok"})
        if url.path == "/version":
            return self.reply(200, {"version": VERSION, "commit": os.environ.get("QUOTE_COMMIT", "unknown")})
        if url.path == "/level":
            amount = (parse_qs(url.query).get("amount") or [""])[0]
            try:
                level = approval_level(amount)
            except ValueError as e:
                return self.reply(400, {"error": str(e)})
            return self.reply(200, {"amount": amount, "level": level, "label": LABELS[level]})
        self.reply(404, {"error": "没有这个地址"})

    def reply(self, status, body, kind="application/json"):
        data = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass  # 不存数据，访问日志也不留


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # 默认 5，十来个连接同时进来会被断开一部分


def make_server(port):
    return Server(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="报价审批小应用")
    ap.add_argument("--port", type=int, default=8780)
    server = make_server(ap.parse_args().port)
    print(f"http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
