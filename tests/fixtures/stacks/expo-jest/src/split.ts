export type Bill = {
  cents: number;
  tipPercent: number;
  people: number;
};

export type Split = {
  total: number;
  shares: number[];
};

/** Whole cents for everyone that add up to the total: the first ones pay the cents left over. */
export function split({ cents, tipPercent, people }: Bill): Split {
  if (!Number.isInteger(people) || people < 1) {
    throw new RangeError(`cannot split between ${people} people`);
  }
  const total = cents + Math.round((cents * tipPercent) / 100);
  const share = Math.floor(total / people);
  const left = total - share * people;
  return {
    total,
    shares: Array.from({ length: people }, (_, i) => (i < left ? share + 1 : share)),
  };
}
