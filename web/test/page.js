import test from "node:test";
import assert from "node:assert";
import { readFileSync, readdirSync } from "node:fs";

const root = new URL("../", import.meta.url);
const read = f => readFileSync(new URL(f, root), "utf8");

test("no script writes HTML from strings", () => {
  for (const f of readdirSync(root).filter(f => f.endsWith(".js")))
    assert.doesNotMatch(read(f), /innerHTML|outerHTML|insertAdjacentHTML|document\.write/, f);
});

test("every element the app looks up exists in the page", () => {
  const html = read("index.html");
  for (const [, id] of read("app.js").matchAll(/\$\("([\w-]+)"\)/g))
    assert.ok(html.includes(`id="${id}"`), id);
});

test("no external script, no key input", () => {
  const html = read("index.html");
  assert.doesNotMatch(html, /<script[^>]+src="https?:/);
  assert.doesNotMatch(html, /type="password"/);
});

test("the check count in the page matches the guard", async () => {
  const { TOTAL_CHECKS, overall } = await import("../check.js");
  assert.ok(read("index.html").includes(`runs 8 of ${TOTAL_CHECKS} checks`));
  assert.equal(overall([]).outcome, "SPONSORED_OK");
});
