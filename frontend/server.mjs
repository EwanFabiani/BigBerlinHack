// Zero-dependency dev server for the unified Brand UI (STRATEGY.md §4: :5173).
// Serves ./public and proxies the four backend services so the browser only
// talks to one origin (no CORS, no tokens in URLs).
//
//   /api/*, /health, /openapi.json, /skills/*  -> Central Brand API   (:8000)
//   /updating-api/*                             -> Brand Updating /api/* (:8002)
//   /brandit-api/*                              -> Brandit /api/*      (:8003)
//   /mcp-probe                                  -> MCP server /mcp     (:8001, reachability only)
//
// Override targets with env vars (e.g. when a port is taken locally):
//   CENTRAL_API=http://127.0.0.1:8000 UPDATING_API=... BRANDIT_API=... MCP_API=... PORT=5173 node server.mjs
import http from "node:http";
import { readFile, stat } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(fileURLToPath(new URL(".", import.meta.url)), "public");
const PORT = Number(process.env.PORT || 5173);
const T = {
  central: process.env.CENTRAL_API || "http://127.0.0.1:8000",
  mcp: process.env.MCP_API || "http://127.0.0.1:8001",
  updating: process.env.UPDATING_API || "http://127.0.0.1:8002",
  brandit: process.env.BRANDIT_API || "http://127.0.0.1:8003",
};
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json" };

function route(url) {
  if (url === "/health" || url === "/openapi.json" || url.startsWith("/api/") || url.startsWith("/skills/")) return [T.central, url];
  if (url.startsWith("/updating-api/")) return [T.updating, "/api/" + url.slice("/updating-api/".length)];
  if (url.startsWith("/brandit-api/")) return [T.brandit, "/api/" + url.slice("/brandit-api/".length)];
  if (url === "/mcp-probe") return [T.mcp, "/mcp"];
  return null;
}

function proxy(req, res, base, path) {
  const target = new URL(path, base);
  const headers = { ...req.headers, host: target.host };
  delete headers.origin; // Brandit rejects non-local Origins; the browser origin is ours anyway.
  delete headers.referer;
  const up = http.request(target, { method: req.method, headers }, (r) => {
    res.writeHead(r.statusCode || 502, r.headers);
    r.pipe(res);
  });
  up.setTimeout(60_000, () => up.destroy(new Error("timeout")));
  up.on("error", (e) => {
    if (res.headersSent) return res.destroy();
    res.writeHead(502, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ detail: `Service unreachable (${base}): ${e.code || e.message}`, unreachable: true }));
  });
  req.pipe(up);
}

async function serveStatic(req, res) {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (p.endsWith("/")) p += "index.html";
  const file = normalize(join(ROOT, p));
  if (!file.startsWith(ROOT)) { res.writeHead(403); return res.end(); }
  try {
    const s = await stat(file);
    if (!s.isFile()) throw new Error("not a file");
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    res.end(await readFile(file));
  } catch {
    res.writeHead(200, { "Content-Type": TYPES[".html"] });
    res.end(await readFile(join(ROOT, "index.html"))); // SPA fallback
  }
}

http.createServer((req, res) => {
  const q = req.url.indexOf("?");
  const pathOnly = q < 0 ? req.url : req.url.slice(0, q);
  const r = route(pathOnly);
  if (r) return proxy(req, res, r[0], r[1] + (q < 0 ? "" : req.url.slice(q)));
  serveStatic(req, res);
}).listen(PORT, "127.0.0.1", () => {
  console.log(`Unified Brand UI: http://localhost:${PORT}/`);
  for (const [k, v] of Object.entries(T)) console.log(`  ${k.padEnd(8)} -> ${v}`);
});
