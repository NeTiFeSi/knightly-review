import { AndroidTarget } from "../card/e2e/lib/android.mjs";
const t = new AndroidTarget(process.argv[2]); await t.assertSafe();
let p = await t.page();
console.log("before:", await p.evaluate(() => !!window.__kr87), (await t.currentCard(p)));
await p.evaluate(() => typeof showAnswer === "function" && showAnswer()); await new Promise(r => setTimeout(r, 1500));
await t.gradeNative(1); await new Promise(r => setTimeout(r, 2500));
p = await t.page();
console.log("after:", await p.evaluate(() => !!window.__kr87), (await t.currentCard(p)), t.studyScreen?.());
t.disconnect();
