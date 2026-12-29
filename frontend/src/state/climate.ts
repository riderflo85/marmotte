/**
 * The texts of the climate and of the times of the babyphone. It sends values already corrected, rounded and coloured:
 * the app only writes them.
 */

/** « 19,4 °C »: one decimal after a comma, and a no-break space before the unit. */
export function temperatureText(valueC: number): string {
  return `${valueC.toFixed(1).replace(".", ",")}\u00a0°C`;
}

/** « 48 % », with a no-break space. */
export function humidityText(value: number): string {
  return `${value}\u00a0%`;
}

/**
 * The time of the phone, on 24 hours (« 14:32 »), of what was `ageS` seconds old when it was received at `receivedAt`
 * (ms). The babyphone gives ages, not times: its clock may be wrong.
 */
export function timeOfAge(receivedAt: number, ageS: number): string {
  // https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Date/toLocaleTimeString
  return new Date(receivedAt - ageS * 1000).toLocaleTimeString("fr-FR", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}
