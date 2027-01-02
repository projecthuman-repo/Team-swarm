import { formatAmount, parseAmount } from '../money';

describe('parseAmount', () => {
  it.each([
    ['12', 1200],
    ['12.5', 1250],
    ['12,50', 1250],
    [' 0.07 ', 7],
  ])('reads %j as %d cents', (text, cents) => {
    expect(parseAmount(text)).toBe(cents);
  });

  it.each(['', '.', '12.', '1.234', '-3', '1e3', 'ten'])('takes %j for no amount', (text) => {
    expect(parseAmount(text)).toBeNull();
  });
});

it('writes an amount with both digits of its cents', () => {
  expect(formatAmount(1200)).toBe('12.00');
  expect(formatAmount(1205)).toBe('12.05');
  expect(formatAmount(7)).toBe('0.07');
});
