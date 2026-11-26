// P2: one decision per process. stdin: {"state": <stored|null>, "event": {...}} or {"state": <stored|null>, "events": [...]} (batch, for replays).
// stdout: one JSON object. No daemon, no state kept between calls. Exit 0 with an answer, 2 on a wrong Node version or bad input.
import { build, decide, pinned } from "./transitions.mjs";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  try {
    pinned();
    const req = JSON.parse(input || "{}"), m = build();
    if (Array.isArray(req.events)) {
      let st = req.state ?? null;
      const results = req.events.map((e) => { const r = decide(m, st, e); if (r.ok) st = r.state; return r; });
      process.stdout.write(JSON.stringify({ results, state: st }) + "\n");
    } else process.stdout.write(JSON.stringify(decide(m, req.state ?? null, req.event)) + "\n");
  } catch (e) {
    process.stdout.write(JSON.stringify({ error: e.message }) + "\n");
    process.exitCode = 2;
  }
});
