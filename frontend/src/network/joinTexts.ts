import { type JoinFailureOut, JoinReason } from "../api/generated";

/** What the parent reads once a network is chosen, before the setup Wi-Fi closes (provisional texts: lot 12). */
export function joiningText(ssid: string): string {
  return `Le babyphone rejoint « ${ssid} », son Wi-Fi va disparaître. Remets ton téléphone sur ce réseau, puis ouvre Marmotte dans 2 minutes environ. Si le Wi-Fi du babyphone réapparaît, reviens ici : la page dira pourquoi.`;
}

/** What the parent reads when the chosen network could not be used (provisional texts: lot 12). */
export function joinFailureText({ ssid, reason }: JoinFailureOut): string {
  switch (reason) {
    case JoinReason.WRONG_PASSWORD:
      return `Mot de passe refusé pour « ${ssid} ».`;
    case JoinReason.NOT_FOUND:
      return `Réseau introuvable : « ${ssid} ».`;
    case JoinReason.NO_ADDRESS:
      return `Pas d'adresse reçue de « ${ssid} ».`;
    case JoinReason.NO_INTERNET:
      return `Ce réseau n'a pas internet : « ${ssid} ».`;
    case JoinReason.FAILED:
      return `La connexion à « ${ssid} » a échoué.`;
    default: {
      // A new reason in the API breaks the build here.
      const unhandled: never = reason;
      return unhandled;
    }
  }
}
