/**
 * What the parent reads when the renewal of the certificate is late (provisional text: lot 12): the days that are left
 * ("aujourd'hui" at 0), and what to do, since the babyphone renews it by itself once it reaches the internet.
 */
export function certificateText(days: number): string {
  const left = days === 0 ? "aujourd'hui" : `dans ${days} ${days === 1 ? "jour" : "jours"}`;
  return `Le certificat du babyphone expire ${left}. Laisse-le branché sur un réseau qui a internet.`;
}
