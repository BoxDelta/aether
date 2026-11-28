import { describe, expect, it } from "vitest";

import tokens from "../../docs/design-system/tokens.json";
import themeCss from "./theme.css?raw";

// theme.css is generated from the owner-approved tokens. These tests fail if either
// changes without the other, so no screen can drift from the Design System.
function declared(name: string): string | undefined {
  const match = new RegExp(`^\\s*--${name}:\\s*([^;]+);`, "m").exec(themeCss);
  return match?.[1]?.trim();
}

describe("theme.css matches docs/design-system/tokens.json", () => {
  it("has every colour", () => {
    for (const token of tokens.color.tokens) {
      expect(declared(`color-${token.name}`), token.name).toBe(token.value.dark);
    }
  });

  it("has every text style", () => {
    for (const group of tokens.type.groups) {
      for (const style of group.styles) {
        expect(declared(`text-${style.name}`), style.name).toBe(style.fontSize);
        expect(declared(`text-${style.name}--line-height`), style.name).toBe(style.lineHeight);
        expect(declared(`text-${style.name}--font-weight`), style.name).toBe(String(style.fontWeight));
      }
    }
  });

  it("has the font families", () => {
    expect(declared("font-sans")).toBe(tokens.type.families.sans);
    expect(declared("font-mono")).toBe(tokens.type.families.mono);
  });

  it("has every spacing, radius and size", () => {
    for (const token of tokens.spacing.tokens) {
      expect(declared(`spacing-${token.name}`), token.name).toBe(token.value);
    }
    for (const token of tokens.radius.tokens) {
      expect(declared(token.name), token.name).toBe(token.value);
    }
    for (const token of tokens.size.tokens) {
      expect(declared(`spacing-${token.name}`), token.name).toBe(token.value);
    }
  });

  it("declares exactly the tokens, once each, and nothing else", () => {
    const declarations = [...themeCss.matchAll(/(?:^|[;{\s])(--[A-Za-z0-9_-]+\*?)\s*:\s*([^;]+);/g)];
    const names = declarations.map((m) => String(m[1]));
    expect(new Set(names).size, "a variable is declared twice").toBe(names.length);

    const resets = names.filter((name) => name.endsWith("*"));
    expect(resets.sort()).toEqual(["--color-*", "--font-*", "--radius-*", "--text-*"]);

    const expected = [
      ...tokens.color.tokens.map((t) => `--color-${t.name}`),
      ...tokens.type.groups.flatMap((g) =>
        g.styles.flatMap((s) => [
          `--text-${s.name}`,
          `--text-${s.name}--line-height`,
          `--text-${s.name}--font-weight`,
        ]),
      ),
      "--font-sans",
      "--font-mono",
      ...tokens.spacing.tokens.map((t) => `--spacing-${t.name}`),
      ...tokens.radius.tokens.map((t) => `--${t.name}`),
      ...tokens.size.tokens.map((t) => `--spacing-${t.name}`),
    ];
    expect(names.filter((name) => !name.endsWith("*")).sort()).toEqual(expected.sort());
  });
});
