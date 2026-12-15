import { describe, expect, it } from "vitest";

import { formatBytes, formatDuration, formatMoney, splitHighlights } from "./format";

describe("format helpers", () => {
  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(50 * 1024 * 1024)).toBe("50 MB");
  });

  it("formats money and keeps missing values visible", () => {
    expect(formatMoney("1234.5", "USD")).toBe("USD 1,234.50");
    expect(formatMoney(null)).toBe("—");
  });

  it("formats durations", () => {
    expect(formatDuration(450)).toBe("450 ms");
    expect(formatDuration(2500)).toBe("2.5 s");
    expect(formatDuration(125_000)).toBe("2m 5s");
  });

  it("splits search highlights", () => {
    expect(splitHighlights("Bill to «Globex» Corp")).toEqual([
      { text: "Bill to ", hit: false },
      { text: "Globex", hit: true },
      { text: " Corp", hit: false },
    ]);
  });
});
