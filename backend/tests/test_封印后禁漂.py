"""assert_封印后禁漂：封印对外成功必须能核到封印证（卷号、目标快照、封印时），
目标快照态已进封印；无封印证漂目标整拒带固定错码；封印与改目标同窗只许一笔成功。

夹具：rollback_seal_ok.json / 封印改目标交错.json / 邻卷封印串.json
范围：只核封印后改目标；半截撕裂路径见 test_揭封印再改.py。
"""
import json
from pathlib import Path

import pytest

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
    点号 = r.json()["点号"]
    水位 = r.json()["水位"]
    return 点号, 水位


def test_夹具_ok_在场():
    j = json.loads((夹具目录 / "rollback_seal_ok.json").read_text(encoding="utf-8"))
    assert j["断言"]["封印后"]["回封号前缀"] == "回封"


def test_封印成功必带封印证四字段(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, 水位 = _立点封(client)
    r = client.post("/封印", json={"点号": 点号, "水位": 水位})
    assert r.status_code == 200, r.text
    核 = r.json()
    # 核证四字段：卷号、封印有无、目标快照、核对点；回封号点进核证
    assert 核["卷号"] == "卷甲"
    assert 核["封印有无"] == "有"
    assert 核["目标快照"] == "快-甲-0001"
    assert 核["核对点"] == "通过"
    assert 核["错码"] == ""
    assert 核["回封号"].startswith("回封")
    assert 核["封印时"]
    # 目标快照态已进封印
    assert 快照态("快-甲-0001") == "封印"
    p = 点行(点号)
    assert p["封印"] == "是" and p["封印证"] == 核["回封号"]
    # 封印栏不再空，回封号与卷号同屏可对拍
    栏 = client.get("/封印栏").json()
    assert len(栏) == 1 and 栏[0]["回封号"] == 核["回封号"] and 栏[0]["卷号"] == "卷甲"
    # 票根三要素同批：卷号、目标快照、封印时
    票 = 有效票(点号=点号)
    assert 票["卷号"] == "卷甲"
    assert 票["目标快照"] == "快-甲-0001"
    assert 票["封印时"] == p["封印时"] == 核["封印时"]


def test_同票经get核证同源刷新(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, 水位 = _立点封(client)
    client.post("/封印", json={"点号": 点号, "水位": 水位})
    g = client.get("/封印证", params={"点号": 点号}).json()
    assert g["核对点"] == "通过" and g["封印有无"] == "有"
    # 回滚点页与快照簿封印态同源：两处读出来一致
    回 = [x for x in client.get("/回滚点").json() if x["点号"] == 点号][0]
    簿 = [x for x in client.get("/快照簿").json() if x["快照号"] == "快-甲-0001"][0]
    assert 回["封印证"] == g["回封号"] and 簿["态"] == "封印"


def test_封印后禁漂_固定错码(client):
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    client.post("/封印", json={"点号": 点号, "水位": 水位})
    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert 错码(r) == "封印后禁漂"
    # 目标未被撬动
    assert 点行(点号)["目标快照"] == "快-甲-0001"
    assert 快照态("快-甲-0001") == "封印"
    # 封印有无与错码同屏
    核 = client.get("/封印证", params={"点号": 点号}).json()
    assert 核["封印有无"] == "有" and 核["核对点"] == "通过"


def test_无封印改目标放行且回包带无证核证(client):
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert r.status_code == 200, r.text
    核 = r.json()
    # 改目标回包必须仍能核：无封印证、错码空、新水位
    assert 核["封印有无"] == "无"
    assert 核["回封号"] == ""
    assert 核["目标快照"] == "快-甲-0002"
    assert 核["水位"] == 水位 + 1
    assert 核["错码"] == ""
    assert 点行(点号)["水位"] == 水位 + 1


def test_改目标回包缺证整拒(client):
    """服务层直造“回滚点挂封印字样但无票”的脏态，改目标必须整拒，不漂。"""
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    with 摘触发器():
        c = 裸库()
        try:
            c.execute(
                "UPDATE 回滚点 SET 封印证=? WHERE 点号=?", ("帧-假证-0001", 点号)
            )
            c.commit()
        finally:
            c.close()
    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位}
    )
    assert 错码(r) == "封印后禁漂"
    assert 点行(点号)["目标快照"] == "快-甲-0001"


def test_邻卷封印票禁串(client):
    造卷快("卷甲", ("快-甲-0001",))
    造卷快("卷乙", ("快-乙-0001",))
    # 立点即拒串卷
    r = client.post("/立回滚点", json={"卷号": "卷甲", "目标快照": "快-乙-0001"})
    assert 错码(r) == "邻卷封印票禁串"
    点号, 水位 = _立点封(client, "卷甲", "快-甲-0001")
    # 改目标串到邻卷同样拒
    r = client.post(
        "/改目标", json={"点号": 点号, "新目标": "快-乙-0001", "水位": 水位}
    )
    assert 错码(r) == "邻卷封印票禁串"
    # 封甲不波及乙：样张按卷号回翻，乙仍是活且乙封印栏为空
    assert 快照态("快-乙-0001") == "活"
    client.post("/封印", json={"点号": 点号, "水位": 水位})
    assert client.get("/封印栏", params={"卷号": "卷乙"}).json() == []
    乙样 = client.get("/快照簿", params={"卷号": "卷乙"}).json()
    assert all(x["态"] == "活" for x in 乙样) and 乙样[0]["快照号"] == "快-乙-0001"


def test_同窗封印改目标只许一笔(client):
    造卷快(快照号s=("快-甲-0001", "快-甲-0002"))
    点号, 水位 = _立点封(client)
    果 = []
    import threading

    def 封印侧():
        果.append(("封印", client.post("/封印", json={"点号": 点号, "水位": 水位})))

    def 改侧():
        果.append((
            "改目标",
            client.post(
                "/改目标",
                json={"点号": 点号, "新目标": "快-甲-0002", "水位": 水位},
            ),
        ))

    t1, t2 = threading.Thread(target=封印侧), threading.Thread(target=改侧)
    t1.start(); t2.start(); t1.join(); t2.join()
    成功 = [n for n, r in 果 if r.status_code == 200]
    失败 = [r for _, r in 果 if r.status_code != 200]
    assert len(成功) == 1
    assert len(失败) == 1
    # 败者固定错码（对撞或已封禁漂，均为封印闸口固定码）
    assert 错码(失败[0]) in ("封印改目标同窗只许一笔", "封印后禁漂")


def test_动画帧号禁冒充回封(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, _ = _立点封(client)
    c = 裸库()
    try:
        with pytest.raises(Exception) as ei:
            c.execute(
                "INSERT INTO 封印册(封印证,点号,卷号,目标快照,封印时,态)"
                " VALUES(?,?,?,?,?, '有效')",
                ("帧-动画帧-0042", 点号, "卷甲", "快-甲-0001", "2026-12-03T00:00:00Z"),
            )
        assert "回封" in str(ei.value)
        c.rollback()
    finally:
        c.close()
    # 服务层号校验同样挡
    with pytest.raises(封.封印异常) as ei2:
        封._验回封号("帧-动画帧-0042")
    assert ei2.value.错码 == "帧号冒充回封"
    # 封印栏依然为空，无假绿
    assert client.get("/封印栏").json() == []


def test_回封号禁止运营手填(client):
    """接口体不接收回封号：客户端无法指定，全部服务端签发。"""
    造卷快(快照号s=("快-甲-0001",))
    r = client.post(
        "/封印回滚点",
        json={"卷号": "卷甲", "目标快照": "快-甲-0001", "回封号": "回封-手填-0001"},
    )
    assert r.status_code == 200
    发 = r.json()["回封号"]
    assert 发.startswith("回封") and 发 != "回封-手填-0001"


def test_同快照不可重复封印(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, 水位 = _立点封(client)
    client.post("/封印", json={"点号": 点号, "水位": 水位})
    # 再起一个同目标点试图封印
    r2 = client.post("/立回滚点", json={"卷号": "卷甲", "目标快照": "快-甲-0001"})
    点2 = r2.json()["点号"]
    r = client.post("/封印", json={"点号": 点2, "水位": 1})
    assert 错码(r) == "目标快照已进封印"
    assert len(client.get("/封印栏").json()) == 1


def test_影卷核三数同批(client):
    造卷快(快照号s=("快-甲-0001",))
    点号, 水位 = _立点封(client)
    client.post("/封印", json={"点号": 点号, "水位": 水位})
    核 = client.get("/影卷核").json()
    # 回滚点、快照簿、影卷核同批
    assert 核["封印回滚点"] == 核["封印票"] == 核["封印态快照"] == 1
    assert 核["同批"] == "同批" and 核["核对位"] == "通过"
