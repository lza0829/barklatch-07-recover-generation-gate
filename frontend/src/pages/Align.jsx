import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Align() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      setData(await api.align());
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const closeLedger = async (id) => {
    setErr("");
    setMsg("");
    try {
      await api.closeGenerationLedger({ ledger_id: id, note: "已核销" });
      setMsg(`未加代账#${id} 已核销`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="page">
      <h1>对读屏</h1>
      <p className="sub">
        板卡闩态、开窗、待补漏喂、未加代账、世代重放与近节拍放在同一屏互证。世代口径：
        <strong>{data?.世代口径 || "—"}</strong>
      </p>
      <div className="panel">
        <div className="row">
          <button className="ghost" onClick={load}>
            刷新对读
          </button>
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>
      {data && (
        <>
          <div className="panel">
            <h3>板卡投影</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>名称</th>
                  <th>闩态</th>
                  <th>世代</th>
                  <th>最后喂狗</th>
                </tr>
              </thead>
              <tbody>
                {data.板卡投影?.map((b) => (
                  <tr key={b.id}>
                    <td className="mono">{b.id}</td>
                    <td>{b.name}</td>
                    <td>
                      <span className={`tag ${b.latch_state === "开闩" ? "open" : "tripped"}`}>{b.latch_state}</span>
                    </td>
                    <td className="mono">{b.feed_generation}</td>
                    <td className="mono">{b.last_feed_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>世代重放与互证</h3>
            <table>
              <thead>
                <tr>
                  <th>板</th>
                  <th>闩态</th>
                  <th>现役世代</th>
                  <th>重放世代</th>
                  <th>一致</th>
                  <th>依据</th>
                </tr>
              </thead>
              <tbody>
                {(data.世代重放 || []).map((g) => (
                  <tr key={g.board_id}>
                    <td className="mono">{g.board_id}</td>
                    <td>{g.闩态}</td>
                    <td className="mono">{g.现役世代}</td>
                    <td className="mono">{g.重放世代}</td>
                    <td>
                      <span className={`tag ${g.世代一致 ? "open" : "tripped"}`}>{g.世代一致 ? "一致" : "不一致"}</span>
                    </td>
                    <td className="mono">
                      {(g.依据 || []).map((e) => `${e.来源}:${e.世代}`).join(" / ") || "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>未加代账 · {data.未加代账?.length || 0}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>世代</th>
                  <th>状态</th>
                  <th>详情</th>
                  <th>开立</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {(data.未加代账 || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.id}</td>
                    <td className="mono">{m.board_id}</td>
                    <td className="mono">{m.generation}</td>
                    <td>
                      <span className="tag tripped">{m.status}</span>
                    </td>
                    <td>{m.detail}</td>
                    <td className="mono">{m.opened_at}</td>
                    <td>
                      <button className="ghost" onClick={() => closeLedger(m.id)}>
                        核销
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>待补漏喂 · {data.待补漏喂?.length || 0}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {(data.待补漏喂 || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.id}</td>
                    <td className="mono">{m.board_id}</td>
                    <td>{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel">
            <h3>开窗投影 · {data.开窗投影?.length || 0}</h3>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", color: "#cbb79a", margin: 0 }}>
              {JSON.stringify(data.开窗投影 || [], null, 2)}
            </pre>
          </div>
        </>
      )}
    </div>
  );
}
