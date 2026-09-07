import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

/**
 * jsdom has no layout engine, so a rendering test cannot catch this class of bug: the
 * header buttons were all present, focusable and wired to their handlers, and every
 * component test passed - but `.header-right` had no CSS rule at all, so it fell back to
 * `display: block`, stacked its children into a 120px column inside a 56px header, and
 * pushed the last button (settings) out below it where `.app-content` swallowed the
 * click. Asserting on the stylesheet is the only automatable guard we have here.
 */
const css = readFileSync(resolve(process.cwd(), "src/App.css"), "utf-8");

function ruleFor(selector: string): string {
  const start = css.indexOf(`${selector} {`);
  if (start === -1) return "";
  const open = css.indexOf("{", start);
  const close = css.indexOf("}", open);
  return css.slice(open + 1, close);
}

describe("header layout", () => {
  it("lays the right-hand controls out in a row", () => {
    const rule = ruleFor(".header-right");

    expect(rule).not.toBe("");
    expect(rule).toMatch(/display:\s*flex/);
  });

  it("keeps them on one line so they cannot spill out of the fixed-height header", () => {
    expect(ruleFor(".header-right")).toMatch(/flex-wrap:\s*nowrap/);
  });
});
