/** Whether the babyphone takes this password: 8 to 63 characters, or 64 hexadecimal signs. Never trimmed. */
export function isWifiPassword(password: string): boolean {
  // Code points, as the API counts them: `length` counts UTF-16 units.
  const { length } = [...password];
  return (length >= 8 && length <= 63) || /^[0-9A-Fa-f]{64}$/.test(password);
}
