// Line-by-line difference between two texts: [{ t: "same" | "add" | "del", s: "line" }], or null if too large.
export function lineDiff(a, b) {
  const x = a.split("\n"), y = b.split("\n");
  if (x.length * y.length > 400000) return null;
  const dp = Array.from({ length: x.length + 1 }, () => new Int32Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) dp[i][j] = x[i] === y[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) { out.push({ t: "same", s: x[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ t: "del", s: x[i++] });
    else out.push({ t: "add", s: y[j++] });
  }
  while (i < x.length) out.push({ t: "del", s: x[i++] });
  while (j < y.length) out.push({ t: "add", s: y[j++] });
  return out;
}

// "20261129-065752" -> "29/11 06:57"
export function fmtVersion(v) { return v.slice(6, 8) + "/" + v.slice(4, 6) + " " + v.slice(9, 11) + ":" + v.slice(11, 13); }

export function isPathLike(s) { return /^\//.test(s) || /^[A-Za-z]:[\\/]/.test(s); }
