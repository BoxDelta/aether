import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

import tokens from "../../../docs/design-system/tokens.json";

// tailwind-merge only knows Tailwind's default scales. Tell it our token names, or it
// would keep both `p-space-2` and `p-space-4`, and treat `text-page-title` (a size) and
// `text-text` (a colour) as the same group.
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      color: tokens.color.tokens.map((token) => token.name),
      text: tokens.type.groups.flatMap((group) => group.styles.map((style) => style.name)),
      spacing: [...tokens.spacing.tokens, ...tokens.size.tokens].map((token) => token.name),
      radius: tokens.radius.tokens.map((token) => token.name.replace(/^radius-/, "")),
    },
  },
});

/** The shadcn/ui helper: join class names, and let a later Tailwind class win. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
