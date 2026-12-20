import { checkedScreenPixelRegions } from "./screen-png-region-check";
import type { ScreenPixelComparison } from "./screen-png-compare";

/** Convert verified changed bounds into editable whole-pixel comparison fields. */
export function screenComparisonBoundsFields(result: ScreenPixelComparison) {
  if (!result.bounds || !result.changed) return null;
  const bounds = checkedScreenPixelRegions([result.bounds], result.width, result.height)[0];
  return { left: String(bounds.left), top: String(bounds.top), width: String(bounds.width), height: String(bounds.height) };
}
