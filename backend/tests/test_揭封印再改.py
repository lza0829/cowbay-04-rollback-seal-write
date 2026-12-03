"""test_揭封印再改：揭封印后再改目标须红后绿、解封同时清证与态可点验；
封印半写未提交拉起后回滚点与快照均须未封印；已提交孤儿半截自检拒拉起。

夹具：rollback_seal_torn.json / 封印半写.json / 揭封印后漂目标.json
"""
import json
from pathlib import Path

import pytest

from app import seed
from app.modules import 回滚封印写 as 封
from 封印辅助 import (
    有效票,
    快照态,
    摘触发器,
    裸库,
    错码,
    造卷快,
    点行,
)

夹具目录 = Path(__file__).resolve().parent.parent.parent / "fixtures"


def _立点封(client, 卷号="卷甲", 快照号="快-甲-0001"):
    r = client.post("/立回滚点", json={"卷号": 卷号, "目标快照": 快照号})
    assert r.status_code == 200, r.text
    return r.json()["点号"], r.json()["水位"]


def test_夹具在场():
    for 名 in ("rollback_seal_torn.json", "封印半写.json", "揭封印后漂目标.json"):
        j = json.loads((夹具目录 / 名).read_text(encoding="utf-8"))
        assert "夹具" in j


def test_先揭封印再改红_再封印后禁漂绿(client):
    """联调收口：封印中改目标红 → 揭封印 → 改目标绿（新水位）→ 再封印 → 改目标仍红。"""
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    client.post("/封印", json={"点号": 点号, "水位": 水位})

    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert 错码(r) == "封印后禁漂"

    揭 = client.post("/揭封印", json={"点号": 点号})
    assert 揭.status_code == 200, 揭.text
    核 = 揭.json()
    # 解封同时清证与态，可点验
    assert 核["封印有无"] == "无" and 核["回封号"] == ""
    assert 核["快照态"] == "活" and 核["错码"] == ""
    p = 点行(点号)
    assert p["封印"] == "否" and p["封印证"] == "" and p["封印时"] == ""
    assert 快照态("快-甲-0001") == "活"

    # 解封后改目标允许新水位
    改 = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert 改.status_code == 200, 改.text
    assert 改.json()["目标快照"] == "快-甲-0002"
    assert 改.json()["水位"] == 水位 + 1

    # 再封印（带新水位），封印后禁漂仍绿——即改目标依旧红
    r封 = client.post("/封印", json={"点号": 点号, "水位": 水位 + 1})
    assert r封.status_code == 200, r封.text
    assert 快照态("快-甲-0002") == "封印"
    r再 = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0001", "水位": 水位 + 1}
    )
    assert 错码(r再) == "封印后禁漂"


def test_揭封印清旧票且可再封新票(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, 水位 = _立点封(client)
    头票 = client.post("/封印", json={"点号": 点号, "水位": 水位}).json()["回封号"]
    client.post("/揭封印", json={"点号": 点号})
    c = 裸库()
    try:
        旧 = dict(c.execute("SELECT * FROM 封印册 WHERE 封印证=?", (头票,)).fetchone())
        assert 旧["态"] == "已揭"
        assert c.execute(
            "SELECT COUNT(*) FROM 封印册 WHERE 点号=? AND 态='有效'", (点号,)
        ).fetchone()[0] == 0
    finally:
        c.close()
    再 = client.post("/封印", json={"点号": 点号, "水位": 水位})
    assert 再.status_code == 200, 再.text
    新票 = 再.json()["回封号"]
    assert 新票 != 头票 and 新票.startswith("回封")
    assert 有效票(点号=点号)["封印证"] == 新票


def test_未提交半截_关闭即无封印(client):
    """封印半写：裸连接事务内写一半后 rollback（模拟进程在提交前死掉）。"""
    造卷快(快照号s=("快-甲-0001",))
    点号, _ = _立点封(client)
    c = 裸库()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
            " VALUES(?,?,?,?,?, '有效')",
            ("回封-半写-0001", 点号, "卷甲", "快-甲-0001", "2026-12-03T00:00:00Z"),
        )
        c.execute(
            "UPDATE 回滚点 SET 封印='是',封印证=?,封印时=? WHERE 点号=?",
            ("回封-半写-0001", "2026-12-03T00:00:00Z", 点号),
        )
        # 故意不 commit，直接 rollback 模拟半截
        c.rollback()
    finally:
        c.close()
    # 重开连接即“拉起”：回滚点与快照均须未封印
    p = 点行(点号)
    assert p["封印"] == "否" and p["封印证"] == ""
    assert 快照态("快-甲-0001") == "活"
    assert client.get("/封印栏").json() == []
    核 = client.get("/封印证", params={"点号": 点号}).json()
    assert 核["封印有无"] == "无" and 核["核对点"] == "通过"
    # 启动自检通过，不拦正常拉起
    c2 = 裸库()
    try:
        封.启动自检(c2)
    finally:
        c2.close()


def _拒拉起(造脏):
    # 先摘掉守卫触发器才能造出已提交孤儿脏态；造完重建再自检
    with 摘触发器():
        c = 裸库()
        try:
            造脏(c)
            c.commit()
        finally:
            c.close()
    c2 = 裸库()
    try:
        with pytest.raises(封.封印异常) as ei:
            封.启动自检(c2)
        assert ei.value.错码 == "半截封印拒拉起"
    finally:
        c2.close()


def test_已提交孤儿证_自检拒拉起(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, _ = _立点封(client)

    def 脏(c):
        c.execute(
            "UPDATE 回滚点 SET 封印证=? WHERE 点号=?", ("回封-孤儿证-0001", 点号)
        )
    _拒拉起(脏)


def test_已提交孤儿态_自检拒拉起(client):
    造卷快(快照号s=("快-甲-0001",))

    def 脏(c):
        c.execute("UPDATE 快照簿 SET 态='封印' WHERE 快照号='快-甲-0001'")
    _拒拉起(脏)


def test_已提交孤儿票_自检拒拉起(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, _ = _立点封(client)

    def 脏(c):
        c.execute(
            "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
            " VALUES(?,?,?,?,?, '有效')",
            ("回封-孤儿票-0001", 点号, "卷甲", "快-甲-0001", "2026-12-03T00:00:00Z"),
        )
    _拒拉起(脏)


def test_无封印漂目标整拒固定错码_无证点核证(client):
    """揭封印后漂目标夹具口径：整拒场景错码固定；放行场景回包带无证核证。"""
    j = json.loads((夹具目录 / "揭封印后漂目标.json").read_text(encoding="utf-8"))
    assert j["断言"]["封印中改目标"]["错码"] == "封印后禁漂"
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    # 未封印且回包缺证的服务层防护：改目标成功回包必须能核到“无”
    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert r.status_code == 200
    assert r.json()["封印有无"] == "无" and r.json()["错码"] == ""
