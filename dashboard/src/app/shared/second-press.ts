export const SECOND_PRESS_FLOOR_MS = 700;
export const SECOND_PRESS_QUIET_MS = 300;

export function isSecondPress(
  firstRefusedAt: number | null | undefined,
  lastAttemptAt: number | null | undefined,
  now: number,
): boolean {
  if (!isReading(firstRefusedAt) || !isReading(lastAttemptAt) || !isReading(now)) {
    return false;
  }
  return now - firstRefusedAt >= SECOND_PRESS_FLOOR_MS && now - lastAttemptAt >= SECOND_PRESS_QUIET_MS;
}

function isReading(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
