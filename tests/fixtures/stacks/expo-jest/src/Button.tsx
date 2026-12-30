import { Pressable, StyleSheet, Text } from 'react-native';

type Props = {
  label: string;
  title?: string;
  disabled?: boolean;
  onPress: () => void;
};

/** `title` is what is seen, `label` what a screen reader says. */
export function Button({ label, title = label, disabled = false, onPress }: Props) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.button, (pressed || disabled) && styles.faded]}
    >
      <Text style={styles.title}>{title}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    alignItems: 'center',
    backgroundColor: '#1d4ed8',
    borderRadius: 8,
    minWidth: 44,
    padding: 12,
  },
  faded: {
    opacity: 0.5,
  },
  title: {
    color: '#fff',
    fontSize: 16,
    fontWeight: '600',
  },
});
