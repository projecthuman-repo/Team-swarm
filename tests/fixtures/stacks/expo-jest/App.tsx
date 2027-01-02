import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { BillScreen } from './src/BillScreen';
import { SharesScreen } from './src/SharesScreen';
import type { Bill } from './src/split';

const EMPTY: Bill = { cents: 0, tipPercent: 10, people: 2 };

export default function App() {
  const [bill, setBill] = useState(EMPTY);
  const [showsShares, setShowsShares] = useState(false);

  return (
    <View style={styles.app}>
      {showsShares ? (
        <SharesScreen bill={bill} onBack={() => setShowsShares(false)} />
      ) : (
        <BillScreen
          bill={bill}
          onSplit={(next) => {
            setBill(next);
            setShowsShares(true);
          }}
        />
      )}
      <StatusBar style="auto" />
    </View>
  );
}

const styles = StyleSheet.create({
  app: {
    flex: 1,
    backgroundColor: '#fff',
    paddingHorizontal: 24,
    paddingTop: 72,
  },
});
