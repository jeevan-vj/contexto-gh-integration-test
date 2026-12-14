import { describe, expect, it } from "vitest";

import { DISCONNECT_CONFIRM_MESSAGE, disconnectErrorMessage } from "@/components/connectors/instance-row";
import { ApiError } from "@/lib/api-error";

describe("disconnect copy", () => {
  it("warns that disconnecting removes the indexed evidence", () => {
    expect(DISCONNECT_CONFIRM_MESSAGE).toMatch(/remove/i);
    expect(DISCONNECT_CONFIRM_MESSAGE).not.toMatch(/will remain/i);
  });

  it("shows the API detail when the delete fails", () => {
    const detail = "Could not remove this connector's indexed evidence. The connector was not deleted; retry.";
    expect(disconnectErrorMessage(new ApiError(503, detail))).toBe(detail);
  });

  it("falls back to a generic message for non-API errors", () => {
    expect(disconnectErrorMessage(new TypeError("Failed to fetch"))).toBe(
      "Could not disconnect this connector. Try again."
    );
  });
});
