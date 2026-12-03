"""回滚封印写（实装）。

权威架构（两种可行架构中钉死：权威落回滚点侧，不走快照簿内嵌）：

- 票根：封印册（封印证、点号、卷号、目标快照、封印时），一个回滚点至多一张有效票；
- 指证：回滚点.封印证 / 封印时；派生态：快照簿.态='封印'。
- 快照簿内嵌票根即双写，双写即错：快照簿不存卷号、封印时副本，
  其进入封印态由触发器校验“必须存在同源有效票”，无票不能进封印。
- 全部写操作在单连接 BEGIN IMMEDIATE 事务内完成，提交后再核证；
  核不到封印证即整拒，禁止半截封印假绿。
- 封印与改目标对同一回滚点带“水位”乐观令牌：同窗只许一笔成功，败者带固定错码。

固定错码：
  回滚封印空            无封印证 / 证缺失（整拒）
  封印后禁漂            已封印回滚点禁止改目标
  邻卷封印票禁串        票根卷号与快照/回滚点不一致
  帧号冒充回封          非「回封」前缀号试图入票证列
  封印改目标同窗只许一笔 水位冲突对撞
  目标快照已进封印      目标快照已有有效票
  半截封印拒拉起        启动自检发现孤儿半写
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from app.modules.影卷栈 import 新号, 现在

前缀_回封 = "回封"

错_回滚封印空 = "回滚封印空"
错_封印后禁漂 = "封印后禁漂"
错_邻卷串票 = "邻卷封印票禁串"
错_帧号冒充 = "帧号冒充回封"
错_同窗对撞 = "封印改目标同窗只许一笔"
错_快照已封 = "目标快照已进封印"
错_半写自检 = "半截封印拒拉起"

核证四字段 = ("卷号", "封印有无", "目标快照", "核对点")


class 封印异常(Exception):
    def __init__(self, 错码: str, 细目: str = ""):
        self.错码 = 错码
        super().__init__(错码 + (f"：{细目}" if 细目 else ""))


# ---------- 结构 ----------

def 初始化(c) -> None:
    c.executescript(
        """
CREATE TABLE IF NOT EXISTS 封印册 (
  封印证 TEXT PRIMARY KEY,
  点号 TEXT NOT NULL,
  卷号 TEXT NOT NULL,
  目标快照 TEXT NOT NULL,
  封印时 TEXT NOT NULL,
  态 TEXT NOT NULL DEFAULT '有效'
);
CREATE INDEX IF NOT EXISTS 券_点 ON 封印册(点号);
CREATE UNIQUE INDEX IF NOT EXISTS 券_点_有效
  ON 封印册(点号) WHERE 态='有效';
CREATE UNIQUE INDEX IF NOT EXISTS 券_快照_有效
  ON 封印册(目标快照) WHERE 态='有效';
"""
    )
    _加列(c, "ALTER TABLE 回滚点 ADD COLUMN 封印证 TEXT NOT NULL DEFAULT ''")
    _加列(c, "ALTER TABLE 回滚点 ADD COLUMN 封印时 TEXT NOT NULL DEFAULT ''")
    _加列(c, "ALTER TABLE 回滚点 ADD COLUMN 水位 INTEGER NOT NULL DEFAULT 1")
    c.executescript(
        """
CREATE TRIGGER IF NOT EXISTS 快照态须票
BEFORE UPDATE OF 态 ON 快照簿
WHEN NEW.态='封印' AND COALESCE(OLD.态,'')!='封印'
 AND NOT EXISTS (
   SELECT 1 FROM 封印册
   WHERE 目标快照=NEW.快照号 AND 态='有效'
 )
BEGIN
  SELECT RAISE(ABORT, '快照进封印须持有效封印证');
END;

CREATE TRIGGER IF NOT EXISTS 回滚点证须票插
BEFORE INSERT ON 回滚点
WHEN NEW.封印证!='' AND NOT EXISTS (
  SELECT 1 FROM 封印册
  WHERE 封印证=NEW.封印证 AND 点号=NEW.点号 AND 态='有效'
)
BEGIN
  SELECT RAISE(ABORT, '回滚点挂证须有同源有效票');
END;

CREATE TRIGGER IF NOT EXISTS 回滚点证须票改
BEFORE UPDATE OF 封印证 ON 回滚点
WHEN NEW.封印证!='' AND NOT EXISTS (
  SELECT 1 FROM 封印册
  WHERE 封印证=NEW.封印证 AND 点号=NEW.点号 AND 态='有效'
)
BEGIN
  SELECT RAISE(ABORT, '回滚点挂证须有同源有效票');
END;

CREATE TRIGGER IF NOT EXISTS 票号前缀回封
BEFORE INSERT ON 封印册
WHEN SUBSTR(NEW.封印证,1,2)!='回封'
BEGIN
  SELECT RAISE(ABORT, '封印证前缀须为回封');
END;
"""
    )


def _加列(c, 语句: str) -> None:
    try:
        c.execute(语句)
    except sqlite3.OperationalError:
        pass  # 列已存在


@contextmanager
def _事务(c):
    c.execute("BEGIN IMMEDIATE")
    try:
        yield
        c.commit()
    except Exception:
        c.rollback()
        raise


def _验回封号(号: str) -> None:
    if not isinstance(号, str) or not 号.startswith(前缀_回封):
        raise 封印异常(错_帧号冒充, str(号)[:32])


def _快照属卷(c, 卷, 快) -> bool:
    if 快["源卷"] == 卷["卷号"]:
        return True
    if 卷["态"] == "克隆":
        if 卷["父快照"] == 快["快照号"]:
            return True
        父 = c.execute(
            "SELECT 源卷 FROM 快照簿 WHERE 快照号=?", (卷["父快照"],)
        ).fetchone()
        if 父 and 父["源卷"] == 快["源卷"]:
            return True
    return False


def _取点(c, 点号: str):
    p = c.execute("SELECT * FROM 回滚点 WHERE 点号=?", (点号,)).fetchone()
    if not p:
        raise 封印异常(错_回滚封印空, f"回滚点 {点号} 不存在")
    return p


def _查有效票(c, 点号: str = "", 快照号: str = ""):
    sql = "SELECT * FROM 封印册 WHERE 态='有效'"
    参数 = []
    if 点号:
        sql += " AND 点号=?"
        参数.append(点号)
    if 快照号:
        sql += " AND 目标快照=?"
        参数.append(快照号)
    return c.execute(sql, 参数).fetchone()


# ---------- 写路径 ----------

def 立回滚点(c, 卷号: str, 目标快照: str) -> dict:
    """封印与改目标的共用载体：先立未封印点，入口与封印拆开。"""
    with _事务(c):
        卷 = c.execute("SELECT * FROM 卷册 WHERE 卷号=?", (卷号,)).fetchone()
        快 = c.execute("SELECT * FROM 快照簿 WHERE 快照号=?", (目标快照,)).fetchone()
        if not 卷 or not 快:
            raise 封印异常(错_回滚封印空, "卷或快照不存在")
        if not _快照属卷(c, 卷, 快):
            raise 封印异常(错_邻卷串票, f"{卷号} ↔ {目标快照}")
        点号 = 新号("回封点")
        c.execute(
            "INSERT INTO 回滚点(点号,卷号,目标快照,封印,封印证,封印时,水位,落时)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (点号, 卷号, 目标快照, "否", "", "", 1, 现在()),
        )
    return 核证(c, 点号)


def 封印(c, 点号: str, 水位: int | None = None) -> dict:
    """对已立回滚点封印。对外成功的唯一条件：提交后能核到同源封印证。"""
    with _事务(c):
        p = _取点(c, 点号)
        if 水位 is not None and int(水位) != p["水位"]:
            raise 封印异常(错_同窗对撞, f"水位 {水位} != {p['水位']}")
        if p["封印"] == "是" or p["封印证"]:
            raise 封印异常(错_快照已封, 点号)
        卷 = c.execute("SELECT * FROM 卷册 WHERE 卷号=?", (p["卷号"],)).fetchone()
        快 = c.execute("SELECT * FROM 快照簿 WHERE 快照号=?", (p["目标快照"],)).fetchone()
        if not 卷 or not 快:
            raise 封印异常(错_回滚封印空, "卷或快照不存在")
        if not _快照属卷(c, 卷, 快):
            raise 封印异常(错_邻卷串票, f"{p['卷号']} ↔ {p['目标快照']}")
        if _查有效票(c, 快照号=快["快照号"]):
            raise 封印异常(错_快照已封, 快["快照号"])
        证 = 新号(前缀_回封)
        _验回封号(证)
        ts = 现在()
        # 票根先落，回滚点挂证与快照转态才能过触发器
        c.execute(
            "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
            " VALUES(?,?,?,?,?, '有效')",
            (证, 点号, p["卷号"], 快["快照号"], ts),
        )
        c.execute(
            "UPDATE 回滚点 SET 封印='是', 封印证=?, 封印时=? WHERE 点号=?",
            (证, ts, 点号),
        )
        c.execute(
            "UPDATE 快照簿 SET 态='封印' WHERE 快照号=?", (快["快照号"],)
        )
    核 = 核证(c, 点号)
    if 核["核对点"] != "通过" or not 核["回封号"]:
        # 无证对外即错：宁可整拒，不出假绿
        raise 封印异常(错_回滚封印空, "提交后核不到封印证")
    return 核


def 改目标(c, 点号: str, 新目标: str, 水位: int) -> dict:
    """无封印才允许漂目标；回包必须仍带空封印证与核证，缺证整拒。"""
    with _事务(c):
        p = _取点(c, 点号)
        if 水位 is None or int(水位) != p["水位"]:
            raise 封印异常(错_同窗对撞, f"水位 {水位} != {p['水位']}")
        if p["封印"] == "是" or p["封印证"]:
            raise 封印异常(错_封印后禁漂, 点号)
        卷 = c.execute("SELECT * FROM 卷册 WHERE 卷号=?", (p["卷号"],)).fetchone()
        快 = c.execute("SELECT * FROM 快照簿 WHERE 快照号=?", (新目标,)).fetchone()
        if not 卷 or not 快:
            raise 封印异常(错_回滚封印空, "新目标快照不存在")
        if not _快照属卷(c, 卷, 快):
            raise 封印异常(错_邻卷串票, f"{p['卷号']} ↔ {新目标}")
        c.execute(
            "UPDATE 回滚点 SET 目标快照=?, 水位=水位+1, 落时=? WHERE 点号=?",
            (新目标, 现在(), 点号),
        )
    核 = 核证(c, 点号)
    if 核["封印有无"] != "无" or 核["回封号"] != "":
        raise 封印异常(错_封印后禁漂, "改目标回包仍挂封印证，整拒")
    if 核["核对点"] != "通过":
        raise 封印异常(错_回滚封印空, "改目标后核证未齐")
    return 核


def 揭封印(c, 点号: str) -> dict:
    """解封拨杆：同一事务内同时清封印证与快照态。"""
    with _事务(c):
        p = _取点(c, 点号)
        票 = _查有效票(c, 点号=点号)
        if not 票 or not p["封印证"]:
            raise 封印异常(错_回滚封印空, 点号)
        # 先把派生态拨回活，再清指证，最后票根落账，全程同源
        c.execute(
            "UPDATE 快照簿 SET 态='活' WHERE 快照号=? AND 态='封印'",
            (票["目标快照"],),
        )
        c.execute(
            "UPDATE 回滚点 SET 封印='否', 封印证='', 封印时='' WHERE 点号=?",
            (点号,),
        )
        c.execute(
            "UPDATE 封印册 SET 态='已揭' WHERE 封印证=?", (票["封印证"],)
        )
    核 = 核证(c, 点号)
    if 核["封印有无"] != "无" or 核["快照态"] == "封印":
        raise 封印异常(错_回滚封印空, "解封后证或态未清干净")
    return 核


def 封印回滚点(c, 卷号: str, 目标快照: str) -> dict:
    """兼容旧演示入口：立点（或取本卷未封点）后即刻封印，单事务闭环。"""
    with _事务(c):
        卷 = c.execute("SELECT * FROM 卷册 WHERE 卷号=?", (卷号,)).fetchone()
        快 = c.execute("SELECT * FROM 快照簿 WHERE 快照号=?", (目标快照,)).fetchone()
        if not 卷 or not 快:
            raise 封印异常(错_回滚封印空, "卷或快照不存在")
        if not _快照属卷(c, 卷, 快):
            raise 封印异常(错_邻卷串票, f"{卷号} ↔ {目标快照}")
        if _查有效票(c, 快照号=目标快照):
            raise 封印异常(错_快照已封, 目标快照)
        p = c.execute(
            "SELECT * FROM 回滚点 WHERE 卷号=? AND 目标快照=? AND 封印='否'"
            " ORDER BY 落时 DESC LIMIT 1",
            (卷号, 目标快照),
        ).fetchone()
        if p:
            点号 = p["点号"]
        else:
            点号 = 新号("回封点")
            c.execute(
                "INSERT INTO 回滚点(点号,卷号,目标快照,封印,封印证,封印时,水位,落时)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (点号, 卷号, 目标快照, "否", "", "", 1, 现在()),
            )
        证 = 新号(前缀_回封)
        _验回封号(证)
        ts = 现在()
        c.execute(
            "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
            " VALUES(?,?,?,?,?, '有效')",
            (证, 点号, 卷号, 目标快照, ts),
        )
        c.execute(
            "UPDATE 回滚点 SET 封印='是', 封印证=?, 封印时=? WHERE 点号=?",
            (证, ts, 点号),
        )
        c.execute("UPDATE 快照簿 SET 态='封印' WHERE 快照号=?", (目标快照,))
    核 = 核证(c, 点号)
    if 核["核对点"] != "通过" or not 核["回封号"]:
        raise 封印异常(错_回滚封印空, "提交后核不到封印证")
    return 核


# ---------- 读路径 / 核证 ----------

def 核证(c, 点号: str) -> dict:
    """四字段核证：卷号、封印有无、目标快照、核对点；回封号同屏，错码同屏。"""
    p = c.execute("SELECT * FROM 回滚点 WHERE 点号=?", (点号,)).fetchone()
    if not p:
        return {
            "回封号": "", "点号": 点号, "卷号": "", "封印有无": "无",
            "目标快照": "", "快照态": "", "封印时": "", "水位": None,
            "核对点": "未齐", "错码": 错_回滚封印空,
        }
    票 = c.execute(
        "SELECT * FROM 封印册 WHERE 点号=? AND 态='有效'", (点号,)
    ).fetchone()
    快 = c.execute(
        "SELECT 态 FROM 快照簿 WHERE 快照号=?", (p["目标快照"],)
    ).fetchone()
    快照态 = 快["态"] if 快 else ""
    有证 = bool(p["封印证"]) and 票 is not None
    同源 = (
        票 is not None
        and 票["封印证"] == p["封印证"]
        and 票["卷号"] == p["卷号"]
        and 票["目标快照"] == p["目标快照"]
        and 票["封印时"] == p["封印时"]
    )
    if 有证:
        通过 = 同源 and 快照态 == "封印"
    else:
        通过 = 快照态 != "封印"
    错码 = "" if 通过 else 错_回滚封印空
    return {
        "回封号": p["封印证"],
        "点号": 点号,
        "卷号": p["卷号"],
        "封印有无": "有" if 有证 else "无",
        "目标快照": p["目标快照"],
        "快照态": 快照态,
        "封印时": p["封印时"],
        "水位": p["水位"],
        "核对点": "通过" if 通过 else "未齐",
        "错码": 错码,
    }


def 封印栏(c, 卷号: str = "") -> list[dict]:
    """有效封印票栏：回封号与卷号同屏可对拍。"""
    sql = (
        "SELECT t.封印证 AS 回封号, t.点号, t.卷号, t.目标快照,"
        " t.封印时, p.水位 FROM 封印册 t"
        " JOIN 回滚点 p ON p.点号=t.点号"
        " WHERE t.态='有效'"
    )
    参数 = []
    if 卷号:
        sql += " AND t.卷号=?"
        参数.append(卷号)
    sql += " ORDER BY t.封印时 DESC"
    return [dict(r) for r in c.execute(sql, 参数).fetchall()]


def 按卷回翻(c, 卷号: str) -> list[dict]:
    """样张按卷号回翻：同卷快照由新到旧。"""
    rows = c.execute(
        "SELECT 快照号,源卷,层代,态,打时 FROM 快照簿 WHERE 源卷=?"
        " ORDER BY 层代 DESC, 打时 DESC",
        (卷号,),
    ).fetchall()
    return [dict(r) for r in rows]


def 启动自检(c) -> None:
    """拉起时核对回滚点、快照簿、封印册同批；发现半截孤儿即拒拉起，禁假封印绿。"""
    孤儿证 = c.execute(
        "SELECT 点号 FROM 回滚点 WHERE 封印证!='' AND 点号 NOT IN"
        " (SELECT 点号 FROM 封印册 WHERE 态='有效')"
    ).fetchall()
    孤儿态 = c.execute(
        "SELECT 快照号 FROM 快照簿 WHERE 态='封印' AND 快照号 NOT IN"
        " (SELECT 目标快照 FROM 封印册 WHERE 态='有效')"
    ).fetchall()
    孤儿票 = c.execute(
        "SELECT 封印证 FROM 封印册 t WHERE t.态='有效' AND ("
        " NOT EXISTS (SELECT 1 FROM 回滚点 p WHERE p.点号=t.点号 AND p.封印证=t.封印证)"
        " OR NOT EXISTS (SELECT 1 FROM 快照簿 s WHERE s.快照号=t.目标快照 AND s.态='封印'))"
    ).fetchall()
    if 孤儿证 or 孤儿态 or 孤儿票:
        细 = f"证{len(孤儿证)}/态{len(孤儿态)}/票{len(孤儿票)}"
        raise 封印异常(错_半写自检, 细)
