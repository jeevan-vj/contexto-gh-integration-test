import { describe, expect, it } from "vitest";

import { projectToSelect } from "@/lib/project-selection";

const harbour = [
  { id: 1, tenant_id: 1, name: "ISO 20022 Payments Switch" },
  { id: 4, tenant_id: 1, name: "Order Pipeline" },
];
const globex = [{ id: 5, tenant_id: 4, name: "Portal" }];

describe("projectToSelect", () => {
  it("picks the first project of the selected tenant when none is selected", () => {
    expect(projectToSelect(globex, 4, null)).toBe(5);
  });

  it("ignores a stale project list from the previous tenant", () => {
    expect(projectToSelect(harbour, 4, null)).toBeNull();
  });

  it("replaces a project that belongs to another tenant", () => {
    expect(projectToSelect(globex, 4, 1)).toBe(5);
  });

  it("keeps a valid selection", () => {
    expect(projectToSelect(harbour, 1, 4)).toBeNull();
  });

  it("does nothing without a tenant or projects", () => {
    expect(projectToSelect(harbour, null, null)).toBeNull();
    expect(projectToSelect([], 4, null)).toBeNull();
  });
});
