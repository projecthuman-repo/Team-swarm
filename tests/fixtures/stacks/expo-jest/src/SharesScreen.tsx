import { FlatList, StyleSheet, Text, View } from 'react-native';

import { Button } from './Button';
import { formatAmount } from './money';
import { split, type Bill } from './split';

type Props = {
  bill: Bill;
  onBack: () => void;
};

export function SharesScreen({ bill, onBack }: Props) {
  const { total, shares } = split(bill);

  return (
    <View style={styles.screen}>
      <Text accessibilityRole="header" style={styles.heading}>
        Total {formatAmount(total)}
      </Text>
      <FlatList
        data={shares}
        keyExtractor={(_, index) => String(index)}
        renderItem={({ item, index }) => (
          <Text style={styles.share}>
            Person {index + 1}: {formatAmount(item)}
          </Text>
        )}
      />
      <Button label="Back" onPress={onBack} />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    gap: 16,
    paddingBottom: 48,
  },
  heading: {
    fontSize: 28,
    fontWeight: '700',
  },
  share: {
    fontSize: 18,
    paddingVertical: 8,
  },
});
