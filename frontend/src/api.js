const 基 = "/api";

function 拼参(params) {
  if (!params) return "";
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.append(k, v);
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export async function get(path, params) {
  const r = await fetch(基 + path + 拼参(params));
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function post(path, body = {}) {
  const r = await fetch(基 + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
