import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";

const 空核 = { 回封号: "", 点号: "", 卷号: "", 封印有无: "无", 目标快照: "", 快照态: "", 水位: null, 核对点: "未齐", 错码: "" };

export default function 回滚点() {
  const [点s, set点s] = useState([]);
  const [券s, set券s] = useState([]);
  const [快照s, set快照s] = useState([]);
  const [核, set核] = useState(空核);
  const [选点, set选点] = useState("");
  const [卷号, set卷号] = useState("卷甲");
  const [目标, set目标] = useState("");
  const [新目标, set新目标] = useState("");
  const [错, set错] = useState("");

  const 刷 = async () => {
    set错("");
    const [点行, 券行, 快行] = await Promise.all([
      get("/回滚点"),
      get("/封印栏"),
      get("/快照簿"),
    ]);
    set点s(点行);
    set券s(券行);
    set快照s(快行);
    const 点 = 选点 && 点行.find((r) => r.点号 === 选点) ? 选点 : 点行[0]?.点号 || "";
    set选点(点);
    if (点) set核(await get("/封印证", { 点号: 点 }).catch(() => 空核));
  };

  useEffect(() => {
    刷().catch((e) => set错(String(e)));
  }, []);

  const 取错 = (e) => {
    try {
      const d = JSON.parse(e.message?.replace(/^Error: /, "") || "{}");
      return d.detail?.错码 ? `${d.detail.错码}｜${d.detail.信息 || ""}` : String(e);
    } catch {
      return String(e);
    }
  };

  const 跑 = async (fn) => {
    try {
      set错("");
      await fn();
      await 刷();
    } catch (e) {
      // 封印有无与错码同屏：错误后强制刷新核证
      set错(取错(e));
      await 刷().catch(() => {});
    }
  };

  const 本卷快照 = 快照s.filter((r) => r.源卷 === 卷号);

  return (
    <div className="卡">
      <h2>回滚点 · 封印栏</h2>
      <p>立点（改目标入口）与封印入口拆开；封印成功必带「回封」票，封印后禁漂，解封同时清证与态。</p>
      {错 && <p className="错">{错}</p>}

      <div className="钮行">
        <label>
          卷号
          <select value={卷号} onChange={(e) => { set卷号(e.target.value); set目标(""); set新目标(""); }}>
            <option value="卷甲">卷甲</option>
            <option value="卷乙">卷乙</option>
          </select>
        </label>
        <label>
          目标快照
          <select value={目标} onChange={(e) => set目标(e.target.value)}>
            <option value="">请选择</option>
            {本卷快照.map((r) => (
              <option key={r.快照号} value={r.快照号}>{r.快照号}（{r.态}）</option>
            ))}
          </select>
        </label>
        <button
          className="主"
          disabled={!目标}
          onClick={() => 跑(async () => {
            const r = await post("/立回滚点", { 卷号, 目标快照: 目标 });
            set选点(r.点号);
          })}
        >
          立回滚点（未封印）
        </button>
      </div>

      <div className="钮行">
        <label>
          操作点
          <select value={选点} onChange={async (e) => { set选点(e.target.value); set核(await get("/封印证", { 点号: e.target.value })); }}>
            {点s.map((r) => (
              <option key={r.点号} value={r.点号}>
                {r.点号}｜{r.卷号}｜{r.封印 === "是" ? "已封" : "未封"}
              </option>
            ))}
          </select>
        </label>
        <label>
          新目标（改目标用）
          <select value={新目标} onChange={(e) => set新目标(e.target.value)}>
            <option value="">请选择</option>
            {快照s.filter((r) => r.源卷 === 核.卷号).map((r) => (
              <option key={r.快照号} value={r.快照号}>{r.快照号}（{r.态}）</option>
            ))}
          </select>
        </label>
        <button
          disabled={!选点 || 核.封印有无 === "有"}
          title={核.封印有无 === "有" ? "封印后禁漂" : ""}
          onClick={() => 跑(() => post("/封印", { 点号: 选点, 水位: 核.水位 }))}
        >
          封印
        </button>
        <button
          disabled={!选点 || 核.封印有无 !== "有"}
          onClick={() => 跑(() => post("/改目标", { 点号: 选点, 新目标: 新目标, 水位: 核.水位 }))}
          title={核.封印有无 === "有" ? "封印后改目标整拒" : "无封印才可漂目标"}
        >
          改目标
        </button>
        <button
          disabled={!选点 || 核.封印有无 !== "有"}
          onClick={() => 跑(() => post("/揭封印", { 点号: 选点 }))}
        >
          揭封印（清证与态）
        </button>
        <button onClick={() => 刷().catch((e) => set错(String(e)))}>刷新</button>
      </div>

      <h3>核证（回封号与卷号同屏可对拍，错码同屏）</h3>
      <div className="格">
        {[
          ["卷号", 核.卷号],
          ["封印有无", 核.封印有无],
          ["目标快照", 核.目标快照],
          ["快照态", 核.快照态],
          ["回封号", 核.回封号 || "—"],
          ["水位", 核.水位 ?? "—"],
          ["核对点", 核.核对点],
          ["错码", 核.错码 || "—"],
        ].map(([k, v]) => (
          <div className="项" key={k}>{k}<b>{String(v)}</b></div>
        ))}
      </div>

      <h3>封印栏（有效票）</h3>
      <div className="表壳">
        <table>
          <thead>
            <tr><th>回封号</th><th>卷号</th><th>点号</th><th>目标快照</th><th>封印时</th></tr>
          </thead>
          <tbody>
            {券s.length === 0 ? (
              <tr><td colSpan={5} className="空">暂无有效封印票（按钮亮但栏空即假绿，此栏为唯一权威）</td></tr>
            ) : 券s.map((r) => (
              <tr key={r.回封号}>
                <td>{r.回封号}</td><td>{r.卷号}</td><td>{r.点号}</td>
                <td>{r.目标快照}</td><td>{r.封印时}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>回滚点（与快照簿封印态同源刷新）</h3>
      <div className="表壳">
        <table>
          <thead>
            <tr><th>点号</th><th>卷号</th><th>目标快照</th><th>封印</th><th>封印证</th><th>水位</th></tr>
          </thead>
          <tbody>
            {点s.map((r) => (
              <tr key={r.点号}>
                <td>{r.点号}</td><td>{r.卷号}</td><td>{r.目标快照}</td>
                <td>{r.封印}</td><td>{r.封印证 || "—"}</td><td>{r.水位}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>快照态（分列；样张可按卷号回翻）</h3>
      <div className="钮行">
        <button onClick={() => 刷()}>全部</button>
        <button onClick={async () => set快照s(await get("/快照簿", { 卷号 }))}>按卷号回翻：{卷号}</button>
      </div>
      <div className="表壳">
        <table>
          <thead>
            <tr><th>快照号</th><th>源卷</th><th>层代</th><th>态</th><th>打时</th></tr>
          </thead>
          <tbody>
            {快照s.map((r) => (
              <tr key={r.快照号}>
                <td>{r.快照号}</td><td>{r.源卷}</td><td>{r.层代}</td>
                <td>{r.态 === "封印" ? "封印" : r.态}</td><td>{r.打时}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
