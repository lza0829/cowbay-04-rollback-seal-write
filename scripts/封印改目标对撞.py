#!/usr/bin/env python3
"""封印改目标对撞（独立可跑）。

钉死规则：封印与改目标同窗只许一笔成功，败者带固定错码；
邻卷封印票禁串；动画帧号禁冒充回封。

用法：
  python3 scripts/封印改目标对撞.py            # 临时库自跑全量对撞
  python3 scripts/封印改目标对撞.py --api http://127.0.0.1:12600   # 打在跑服务
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def _内存台():
    临时 = tempfile.mkdtemp(prefix="封印对撞_")
    os.environ["数据目录"] = 临时
    import app.db as dbmod
    from app import seed
    dbmod.数据目录 = Path(临时)
    dbmod.库路径 = Path(临时) / "影卷.db"
    seed.初始化库()
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


class 远程台:
    def __init__(self, 基址: str):
        import httpx
        self.httpx = httpx
        self.基 = 基址.rstrip("/")

    def post(self, path, json=None):
        return self.httpx.post(self.基 + path, json=json)

    def get(self, path, params=None):
        return self.httpx.get(self.基 + path, params=params)


def 错码(r) -> str:
    if r.status_code == 200:
        return ""
    j = r.json()
    d = j.get("detail", j)
    return d["错码"] if isinstance(d, dict) else str(d)


def 对撞一轮(台, 名, 两动作) -> dict:
    果 = []

    def 跑(标签, fn):
        果.append((标签, fn()))

    t = [threading.Thread(target=跑, args=a) for a in 两动作]
    for x in t:
        x.start()
    for x in t:
        x.join()
    成 = [标 for 标, r in 果 if r.status_code == 200]
    败 = [(标, 错码(r)) for 标, r in 果 if r.status_code != 200]
    判 = len(成) == 1
    return {"轮": 名, "成功": 成, "失败": 败, "只许一笔": 判}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="", help="远程服务基址；缺省临时库自跑")
    args = ap.parse_args()
    台 = 远程台(args.api) if args.api else _内存台()

    # seed：卷甲两枚活快照（自跑模式造数；初始化库已预置卷甲/卷乙，幂等补快照）
    if not args.api:
        from app.db import 连接
        from app.modules.影卷栈 import 现在
        c = 连接()
        c.execute(
            "INSERT OR IGNORE INTO 卷册(卷号,名,态,父快照,入册时) VALUES(?,?,?,?,?)",
            ("卷甲", "业务数据甲", "源", "", 现在()),
        )
        for i in ("0001", "0002"):
            c.execute(
                "INSERT OR IGNORE INTO 快照簿(快照号,源卷,层代,态,引用数,摘要,打时)"
                " VALUES(?,?,?,'活',0,?,?)",
                (f"快-甲-{i}", "卷甲", int(i), f"cow:{i}", 现在()),
            )
        c.commit()
        c.close()

    立 = 台.post("/立回滚点", json={"卷号": "卷甲", "目标快照": "快-甲-0001"})
    立.raise_for_status()
    点号 = 立.json()["点号"]

    def 当前():
        return 台.get("/封印证", params={"点号": 点号}).json()

    def 归位(目标):
        """把点拨回未封印、目标=指定快照，返回当前水位（消除前一轮竞态）。"""
        核 = 当前()
        if 核["封印有无"] == "有":
            台.post("/揭封印", json={"点号": 点号}).raise_for_status()
            核 = 当前()
        if 核["目标快照"] != 目标:
            台.post("/改目标", json={
                "点号": 点号, "新目标": 目标, "水位": 核["水位"],
            }).raise_for_status()
            核 = 当前()
        return 核["水位"]

    报告 = []
    w = 归位("快-甲-0001")
    报告.append(对撞一轮(
        台, "封印×改目标",
        (
            ("封印", lambda: 台.post("/封印", json={"点号": 点号, "水位": w})),
            ("改目标", lambda: 台.post(
                "/改目标",
                json={"点号": 点号, "新目标": "快-甲-0002", "水位": w})),
        ),
    ))
    w = 归位("快-甲-0001")
    报告.append(对撞一轮(
        台, "改目标×改目标（同水位）",
        (
            ("改目标A", lambda: 台.post(
                "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": w})),
            ("改目标B", lambda: 台.post(
                "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": w})),
        ),
    ))
    w = 归位("快-甲-0001")
    报告.append(对撞一轮(
        台, "封印×封印（同水位）",
        (
            ("封印A", lambda: 台.post("/封印", json={"点号": 点号, "水位": w})),
            ("封印B", lambda: 台.post("/封印", json={"点号": 点号, "水位": w})),
        ),
    ))

    # 邻卷串票
    if not args.api:
        from app.db import 连接
        from app.modules.影卷栈 import 现在
        c = 连接()
        c.execute(
            "INSERT OR IGNORE INTO 卷册(卷号,名,态,父快照,入册时) VALUES(?,?,?,?,?)",
            ("卷乙", "日志卷乙", "源", "", 现在()),
        )
        c.execute(
            "INSERT OR IGNORE INTO 快照簿(快照号,源卷,层代,态,引用数,摘要,打时)"
            " VALUES(?,?,1,'活',0,?,?)",
            ("快-乙-0001", "卷乙", "cow:乙1", 现在()),
        )
        c.commit()
        c.close()
    串 = 台.post("/立回滚点", json={"卷号": "卷甲", "目标快照": "快-乙-0001"})
    报告.append({"轮": "邻卷封印票禁串", "成功": [], "失败": [("立点", 错码(串))],
                 "只许一笔": 错码(串) == "邻卷封印票禁串"})

    # 帧号冒充
    from app.db import 连接
    c = 连接()
    try:
        拦 = False
        try:
            c.execute(
                "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
                " VALUES(?,?,?,?,?, '有效')",
                ("帧-动画帧-0042", 点号, "卷甲", "快-甲-0001", "2026-12-03T00:00:00Z"),
            )
        except Exception:
            拦 = True
            c.rollback()
    finally:
        c.close()
    报告.append({"轮": "动画帧号禁冒充回封", "成功": [], "失败": [("插帧号", "帧号冒充回封" if 拦 else "")],
                 "只许一笔": 拦})

    print(json.dumps(报告, ensure_ascii=False, indent=2))
    全绿 = all(r["只许一笔"] for r in 报告)
    print("对撞收口：", "全绿（同窗只许一笔）" if 全绿 else "存在破口", file=sys.stderr)
    return 0 if 全绿 else 1


if __name__ == "__main__":
    raise SystemExit(main())
