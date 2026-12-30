import { render, screen, userEvent } from '@testing-library/react-native';

import { BillScreen } from '../BillScreen';

const button = (name: string) => screen.getByRole('button', { name });

it('splits only an amount it can read', async () => {
  const onSplit = jest.fn();
  const user = userEvent.setup();
  await render(<BillScreen bill={{ cents: 0, tipPercent: 10, people: 2 }} onSplit={onSplit} />);
  expect(button('Split')).toBeDisabled();
  expect(screen.queryByRole('alert')).not.toBeOnTheScreen();

  const amount = screen.getByLabelText('Amount');
  await user.type(amount, '12.505');
  expect(screen.getByRole('alert')).toHaveTextContent('Enter an amount such as 12.50');
  await user.press(button('Split'));
  expect(onSplit).not.toHaveBeenCalled();

  await user.clear(amount);
  await user.type(amount, '12.50');
  await user.press(button('Split'));
  expect(onSplit).toHaveBeenCalledWith({ cents: 1250, tipPercent: 10, people: 2 });
});

it('keeps at least one person', async () => {
  const user = userEvent.setup();
  await render(<BillScreen bill={{ cents: 0, tipPercent: 0, people: 2 }} onSplit={jest.fn()} />);

  await user.press(button('One person less'));

  expect(screen.getByText('1 person')).toBeOnTheScreen();
  expect(button('One person less')).toBeDisabled();
});
