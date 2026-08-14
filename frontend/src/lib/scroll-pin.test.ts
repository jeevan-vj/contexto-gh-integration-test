import { describe, expect, it } from "vitest";

import { computeScrollTopForBottom, isNearBottom } from "@/lib/scroll-pin";

describe("scroll pin helpers", () => {
  it("identifies a container within the pin threshold", () => {
    expect(isNearBottom(1_000, 770, 200, 30)).toBe(true);
    expect(isNearBottom(1_000, 760, 200, 30)).toBe(false);
  });

  it("calculates the bottom scroll position", () => {
    expect(computeScrollTopForBottom(1_000)).toBe(1_000);
  });
});
