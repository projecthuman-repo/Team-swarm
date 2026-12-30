import { render, screen, userEvent } from '@testing-library/react-native';

import App from '../../App';

const button = (name: string) => screen.getByRole('button', { name });

it('splits a bill with its tip and goes back to it', async () => {
  const user = userEvent.setup();
  await render(<App />);

  await user.type(screen.getByLabelText('Amount'), '100');
  await user.press(screen.getByRole('radio', { name: '15% tip' }));
  await user.press(button('One person more'));
  await user.press(button('Split'));

  expect(screen.getByRole('header', { name: 'Total 115.00' })).toBeOnTheScreen();
  expect(screen.getByText('Person 1: 38.34')).toBeOnTheScreen();
  expect(screen.getByText('Person 3: 38.33')).toBeOnTheScreen();
  expect(screen.queryByText(/^Person 4/)).not.toBeOnTheScreen();

  await user.press(button('Back'));

  expect(screen.getByLabelText('Amount')).toHaveDisplayValue('100.00');
  expect(screen.getByRole('radio', { name: '15% tip' })).toBeChecked();
  expect(screen.getByText('3 people')).toBeOnTheScreen();
});
