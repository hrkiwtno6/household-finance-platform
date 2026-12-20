
export function magnitudeOf(signedAmount: number): number {
  return Math.abs(signedAmount);
}

export function withSignOf(signedAmount: number, magnitude: number): number {
  return (signedAmount < 0 ? -1 : 1) * Math.abs(magnitude);
}
