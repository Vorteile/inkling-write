/* helpers shared by index.html and popup.html */
async function api(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (j.error) throw new Error(j.error);
  return j;
}
function log(ev) { api("/api/log", ev).catch(() => {}); }
function esc(s) { return s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function partial(buf, key) {
  const m = buf.match(new RegExp(`"${key}"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)`));
  if (!m) return "";
  let s = m[1].replace(/\\$/, "");
  try { return JSON.parse(`"${s}"`); } catch { return s; }
}
function diffHtml(a, b) {       // word-level diff: words of b that are new are highlighted
  const A = a.split(/\s+/), B = b.split(/\s+/), n = A.length, m = B.length;
  const L = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  let i = 0, j = 0, out = [];
  while (j < m) {
    if (i < n && A[i] === B[j]) { out.push(esc(B[j])); i++; j++; }
    else if (i < n && L[i + 1][j] >= L[i][j + 1]) i++;
    else { out.push(`<b class="new">${esc(B[j])}</b>`); j++; }
  }
  return out.join(" ");
}
