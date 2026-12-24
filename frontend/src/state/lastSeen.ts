const HOUR_MS = 3_600_000;

/**
 * When a device last opened the app, in words. The babyphone writes that date once an hour at most: under two hours it
 * is « à l'instant ». A date ahead of the clock of the phone too.
 */
export function lastSeenText(lastSeenAt: string, now: number): string {
  const hours = Math.floor((now - Date.parse(lastSeenAt)) / HOUR_MS);
  if (hours < 2) {
    return "Vu à l'instant";
  }
  return hours < 48 ? `Vu il y a ${hours} heures` : `Vu il y a ${Math.floor(hours / 24)} jours`;
}
