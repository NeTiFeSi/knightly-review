// Drive the spike in the test Anki (desktop) or the test app (android): media in, script injected, results out.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { DesktopTarget } from "../card/e2e/lib/desktop.mjs";
import { AndroidTarget, ANDROID } from "../card/e2e/lib/android.mjs";
import { until } from "../card/e2e/lib/common.mjs";
const which = process.argv[2], device = process.argv[3];
const dir = new URL("./media/", import.meta.url).pathname;
const files = readdirSync(dir);
let t, page;
if (which === "desktop") {
  t = new DesktopTarget(); await t.assertSafe();
  for (const f of files) await t.ac("storeMediaFile", { filename: f, data: readFileSync(dir + f).toString("base64") });
  page = await t.openDeck();
} else {
  t = new AndroidTarget(device); await t.ensureDevice?.(); await t.assertSafe();
  if (process.argv[4] !== "skip-push") for (const f of files) execFileSync("adb", ["-s", device, "push", dir + f, ANDROID.media + "/" + f], { stdio: "inherit" });
  page = (await t.openDeck?.()) || (await t.page());
}
await page.evaluate(() => { const s = document.createElement("script"); s.src = "_kr87_spike.js?" + Date.now(); document.body.appendChild(s); });
const r = await until(() => page.evaluate(() => window.__kr87 && window.__kr87.done && window.__kr87), "the spike to finish", 300000, 1000);
console.log(JSON.stringify(r.steps, null, 1));
await t.screenshot(page, new URL(`./out-${which}.png`, import.meta.url).pathname).catch(() => {});
writeFileSync(new URL(`./out-${which}.json`, import.meta.url), JSON.stringify(r, null, 1));
t.disconnect();
