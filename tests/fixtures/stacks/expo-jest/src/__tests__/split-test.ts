import { split } from '../split';

const sum = (shares: number[]) => shares.reduce((a, b) => a + b, 0);

it('gives the cents left over to the first ones', () => {
  expect(split({ cents: 1000, tipPercent: 0, people: 3 })).toEqual({
    total: 1000,
    shares: [334, 333, 333],
  });
});

it('adds the tip in whole cents', () => {
  expect(split({ cents: 1999, tipPercent: 15, people: 1 })).toEqual({
    total: 2299,
    shares: [2299],
  });
});

it.each([2, 3, 6, 7, 19])('loses no cent between %d people', (people) => {
  for (const cents of [1, 99, 1001, 12345]) {
    const { total, shares } = split({ cents, tipPercent: 10, people });
    expect(sum(shares)).toBe(total);
    expect(Math.max(...shares) - Math.min(...shares)).toBeLessThanOrEqual(1);
  }
});

it('refuses to split between nobody', () => {
  expect(() => split({ cents: 1000, tipPercent: 0, people: 0 })).toThrow(RangeError);
});
