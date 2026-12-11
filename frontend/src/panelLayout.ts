// Fit the rendered rails without overwriting the user's saved drag preferences.
export function fittedRightPanelWidth(viewport: number, left: number, requested: number): number {
  const available = Math.max(0, viewport - 56 - left - 360);
  return Math.min(requested, available);
}
