import { useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { Button } from './Button';
import { formatAmount, parseAmount } from './money';
import type { Bill } from './split';

const TIPS = [0, 10, 15, 20];
const MOST_PEOPLE = 20;

type Props = {
  bill: Bill;
  onSplit: (bill: Bill) => void;
};

export function BillScreen({ bill, onSplit }: Props) {
  const [amount, setAmount] = useState(bill.cents > 0 ? formatAmount(bill.cents) : '');
  const [tipPercent, setTipPercent] = useState(bill.tipPercent);
  const [people, setPeople] = useState(bill.people);

  const cents = parseAmount(amount);
  const unreadable = amount !== '' && cents === null;

  return (
    <View style={styles.screen}>
      <Text accessibilityRole="header" style={styles.heading}>
        Split the bill
      </Text>

      <TextInput
        accessibilityLabel="Amount"
        inputMode="decimal"
        onChangeText={setAmount}
        placeholder="0.00"
        style={styles.amount}
        value={amount}
      />
      {unreadable && (
        <Text accessibilityRole="alert" style={styles.problem}>
          Enter an amount such as 12.50
        </Text>
      )}

      <View accessibilityRole="radiogroup" style={styles.row}>
        {TIPS.map((tip) => (
          <Pressable
            key={tip}
            accessibilityRole="radio"
            accessibilityLabel={`${tip}% tip`}
            accessibilityState={{ checked: tip === tipPercent }}
            onPress={() => setTipPercent(tip)}
            style={[styles.tip, tip === tipPercent && styles.chosen]}
          >
            <Text>{tip}%</Text>
          </Pressable>
        ))}
      </View>

      <View style={styles.row}>
        <Button
          label="One person less"
          title="-"
          disabled={people === 1}
          onPress={() => setPeople((n) => n - 1)}
        />
        <Text style={styles.people}>{people === 1 ? '1 person' : `${people} people`}</Text>
        <Button
          label="One person more"
          title="+"
          disabled={people === MOST_PEOPLE}
          onPress={() => setPeople((n) => n + 1)}
        />
      </View>

      <Button
        label="Split"
        disabled={!cents}
        onPress={() => {
          if (cents) onSplit({ cents, tipPercent, people });
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    gap: 16,
  },
  heading: {
    fontSize: 28,
    fontWeight: '700',
  },
  amount: {
    borderColor: '#94a3b8',
    borderRadius: 8,
    borderWidth: 1,
    fontSize: 24,
    padding: 12,
  },
  problem: {
    color: '#b91c1c',
  },
  row: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: 12,
  },
  tip: {
    borderColor: '#94a3b8',
    borderRadius: 8,
    borderWidth: 1,
    padding: 12,
  },
  chosen: {
    backgroundColor: '#dbeafe',
    borderColor: '#1d4ed8',
  },
  people: {
    flex: 1,
    fontSize: 18,
    textAlign: 'center',
  },
});
