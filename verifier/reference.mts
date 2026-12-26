// Independent TypeScript reference for the two ABI results.
export function decision([base, score, floor, price, credit, verified, shadow]: readonly number[]) {
  const amount = (x: number) => Number.isInteger(x) && x >= 0 && x <= 1_000_000_000;
  const wins = [base, score, floor].every(amount) && verified === 1 && score > base + floor;
  const funded = amount(price) && amount(credit) && credit >= price;
  return [Number(wins), wins && funded && shadow === 0 ? price : 0];
}
