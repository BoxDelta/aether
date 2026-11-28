import { describe, expect, it } from "vitest";

import { cn } from "./utils";

describe("cn", () => {
  it("joins class names and skips falsy values", () => {
    expect(cn("a", false, undefined, "b", { c: true, d: false })).toBe("a b c");
  });

  it("lets the later class win within one group of the design tokens", () => {
    expect(cn("p-space-2", "p-space-4")).toBe("p-space-4");
    expect(cn("text-text", "text-text-muted")).toBe("text-text-muted");
    expect(cn("bg-surface-1", "bg-surface-2")).toBe("bg-surface-2");
    expect(cn("text-body", "text-small")).toBe("text-small");
    expect(cn("rounded-md", "rounded-lg")).toBe("rounded-lg");
  });

  it("keeps classes from different groups", () => {
    expect(cn("text-page-title", "text-text")).toBe("text-page-title text-text");
    expect(cn("p-space-2", "text-body")).toBe("p-space-2 text-body");
  });
});
