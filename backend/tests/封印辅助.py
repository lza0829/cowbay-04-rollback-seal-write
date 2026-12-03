"""回滚封印写测试共享辅助：确定性卷/快照造数、HTTP 错码解析、裸库读取。"""
from contextlib import contextmanager

from app.db import 连接
from app.modules import 回滚封印写, 影卷栈


def 造卷快(卷号: str = "卷甲", 快照号s=("快-甲-0001",), 克隆=False):
    """直接落确定性卷与活快照（服务层造数，不走动画帧号通道）。

    先清本卷既有行（演示清台会预置卷甲/卷乙），保证测试确定态；
    同步补 cow 层，使影卷核层数条件可过。
    """
    c = 连接()
    try:
        for 号 in 快照号s:
            c.execute("DELETE FROM cow层叠 WHERE 快照号=?", (号,))
            c.execute("DELETE FROM 快照簿 WHERE 快照号=?", (号,))
        c.execute("DELETE FROM 回滚点 WHERE 卷号=?", (卷号,))
        c.execute("DELETE FROM 封印册 WHERE 卷号=?", (卷号,))
        c.execute("DELETE FROM 卷册 WHERE 卷号=?", (卷号,))
        ts = 影卷栈.现在()
        c.execute(
            "INSERT INTO 卷册(卷号,名,态,父快照,入册时) VALUES(?,?,?,?,?)",
            (卷号, f"名-{卷号}", "源" if not 克隆 else "克隆", "", ts),
        )
        序基 = c.execute("SELECT COALESCE(MAX(序),0) FROM cow层叠").fetchone()[0]
        for i, 号 in enumerate(快照号s, start=1):
            c.execute(
                "INSERT INTO 快照簿(快照号,源卷,层代,态,引用数,摘要,打时)"
                " VALUES(?,?,?,'活',0,?,?)",
                (号, 卷号, i, f"cow:{卷号}:{i}", ts),
            )
            c.execute(
                "INSERT INTO cow层叠(层号,快照号,父层,序,摘要,落时)"
                " VALUES(?,?,?,?,?,?)",
                (f"层-{号}", 号, "", 序基 + i, f"cow:{卷号}:{i}", ts),
            )
        c.commit()
    finally:
        c.close()


@contextmanager
def 摘触发器():
    """半截自检类测试需直接造孤儿脏态：临时摘掉封印守卫触发器，结束后重建。"""
    c = 连接()
    try:
        for 名 in ("快照态须票", "回滚点证须票插", "回滚点证须票改", "票号前缀回封"):
            c.execute(f"DROP TRIGGER IF EXISTS {名}")
        c.commit()
        yield c
    finally:
        回滚封印写.初始化(c)
        c.commit()
        c.close()


def 错码(r) -> str:
    assert r.status_code == 400, r.text
    j = r.json()
    return j["detail"]["错码"] if isinstance(j["detail"], dict) else j["detail"]


def 裸库():
    return 连接()


def 快照态(快照号: str) -> str:
    c = 连接()
    try:
        return c.execute("SELECT 态 FROM 快照簿 WHERE 快照号=?", (快照号,)).fetchone()["态"]
    finally:
        c.close()


def 点行(点号: str) -> dict:
    c = 连接()
    try:
        return dict(c.execute("SELECT * FROM 回滚点 WHERE 点号=?", (点号,)).fetchone())
    finally:
        c.close()


def 有效票(点号: str = "", 快照号: str = ""):
    c = 连接()
    try:
        return 回滚封印写._查有效票(c, 点号, 快照号)
    finally:
        c.close()
