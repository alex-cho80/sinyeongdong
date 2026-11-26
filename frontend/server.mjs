// Minimal Node server in front of Next (dev and production).
//
// Why: the /api/* rewrite proxy in Next forwards the browser's headers verbatim and does
// NOT add the connecting client's address to X-Forwarded-For (no `xfwd`), so the backend
// could not tell clients apart (one shared public rate-limit bucket) and a client could
// pick any X-Forwarded-For it liked. Here every request gets the real peer address
// APPENDED ("<what the client sent>, <peer>"). The backend's uvicorn trusts X-Forwarded-For
// only from this server's address (FORWARDED_ALLOW_IPS) and takes the right-most untrusted
// entry, i.e. the peer appended here; client-supplied values to its left are ignored.
// If a TLS reverse proxy sits in front of this server, add its address to the backend's
// FORWARDED_ALLOW_IPS as well (uvicorn then skips it as trusted).
import { createServer } from "node:http";
import next from "next";

const dev = process.env.NODE_ENV !== "production";
const hostname = process.env.HOSTNAME_BIND ?? "0.0.0.0";
const port = Number(process.env.PORT ?? 3000);

export function peerAddress(socket) {
  const raw = socket?.remoteAddress ?? "";
  return raw.startsWith("::ffff:") ? raw.slice(7) : raw;
}

export function withForwardedFor(headers, peer) {
  const prior = headers["x-forwarded-for"];
  const before = Array.isArray(prior) ? prior.join(", ") : prior;
  return before && before.trim() ? `${before}, ${peer}` : peer;
}

const app = next({ dev, hostname, port });
const handle = app.getRequestHandler();

await app.prepare();
const server = createServer((req, res) => {
  const peer = peerAddress(req.socket);
  if (peer) req.headers["x-forwarded-for"] = withForwardedFor(req.headers, peer);
  handle(req, res);
});
// WebSocket upgrades (dev HMR) go through Next's own handler.
const upgrade = app.getUpgradeHandler?.();
if (upgrade) server.on("upgrade", (req, socket, head) => upgrade(req, socket, head));
server.listen(port, hostname, () => {
  console.log(`> ready on http://${hostname}:${port} (${dev ? "dev" : "production"})`);
});
