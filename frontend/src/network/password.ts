/** Whether the babyphone takes this password: 8 to 63 bytes, or 64 hexadecimal signs. Never trimmed. */
export function isWifiPassword(password: string): boolean {
  // UTF-8 bytes, as NetworkManager counts them: https://developer.mozilla.org/docs/Web/API/TextEncoder/encode
  const { length } = new TextEncoder().encode(password);
  return (length >= 8 && length <= 63) || /^[0-9A-Fa-f]{64}$/.test(password);
}
