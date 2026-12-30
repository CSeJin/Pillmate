import { describe, expect, it } from "vitest";
import { safeNext } from "./next-path";

describe("safeNext", () => {
  it.each([
    ["/graph", "/graph"],
    ["/chat?id=1", "/chat?id=1"],
    [null, "/chat"],
    ["https://evil.com", "/chat"],
    ["//evil.com", "/chat"],
    ["/\\evil.com", "/chat"],
    ["/login?next=/x", "/chat"],
  ])("%s → %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});
