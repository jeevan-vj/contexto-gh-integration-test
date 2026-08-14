import { describe, expect, it } from "vitest";

import { isNearBottom } from "@/hooks/use-pinned-scroll";

describe("usePinnedScroll helpers", () => {
  it("re-exports the pin calculation used by the hook fallback", () => {
    expect(isNearBottom(800, 550, 220, 30)).toBe(true);
    expect(isNearBottom(800, 500, 220, 30)).toBe(false);
  });
});
