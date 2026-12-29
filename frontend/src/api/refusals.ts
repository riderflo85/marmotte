import { RefusalCode } from "./generated";

/** The text for a code the app has no text for. */
const GENERIC_TEXT = "Le babyphone a refusé. Réessaie.";

/** The `code` the API gives when an object is missing (404): it is not a `RefusalCode`. */
const NOT_FOUND_CODE = "not_found";

/** The `code` that nginx gives when an address sends too much (429): it is not a `RefusalCode`, since nginx answers. */
const TOO_MANY_REQUESTS_CODE = "too_many_requests";

function isRefusalCode(code: string): code is RefusalCode {
  return (Object.values(RefusalCode) as string[]).includes(code);
}

// A text for each value of the generated `RefusalCode`: a new code in the API breaks the build here, on `never`.
function textOfRefusalCode(code: RefusalCode): string {
  switch (code) {
    case RefusalCode.MAINTENANCE:
      return "Le babyphone est en maintenance.";
    case RefusalCode.MIC_NOT_OK:
      return "Le micro ne marche pas : la Sieste est impossible. Refais le test du micro.";
    case RefusalCode.NO_RECIPIENT:
      return "Aucun appareil ne reçoit les alertes : choisis-en au moins un.";
    case RefusalCode.NO_VALID_RECIPIENT:
      return "Aucun appareil ne peut recevoir les alertes : active les notifications sur l'un d'eux.";
    case RefusalCode.ALREADY_RUNNING:
      return "C'est déjà lancé.";
    case RefusalCode.SIESTE_RUNNING:
      return "Une Sieste est en cours.";
    case RefusalCode.NOT_IN_SERVICE:
      return "Rien n'est en cours.";
    case RefusalCode.LAST_RECIPIENT:
      return "C'est le dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service.";
    case RefusalCode.TEST_RUNNING:
      return "Un test du micro est déjà en cours.";
    case RefusalCode.DETECTION_UNAVAILABLE:
      return "L'écoute du micro ne tourne pas sur le babyphone.";
    case RefusalCode.DETECTION_STARTING:
      return "Le micro démarre, encore quelques secondes.";
    case RefusalCode.CAMERA_NOT_FAILED:
      return "La caméra n'est pas en panne.";
    case RefusalCode.REBOOT_NOT_NEEDED:
      return "Le babyphone n'a plus rien à réparer.";
    case RefusalCode.REBOOT_UNAVAILABLE:
      return "Le babyphone n'a pas pu redémarrer. Débranche-le, puis rebranche-le.";
    case RefusalCode.LIVE_UNAVAILABLE:
      return "Le live est indisponible sur le babyphone.";
    case RefusalCode.NOT_PAIRED:
      return "Cet appareil n'est plus appairé.";
    case RefusalCode.CROSS_SITE:
      return "Cette demande ne vient pas de l'app : rouvre Marmotte.";
    case RefusalCode.ADMIN_ONLY:
      return "Seul le super admin peut faire cela.";
    case RefusalCode.TOO_MANY_ATTEMPTS:
      return "Trop d'essais : attends quelques minutes avant de réessayer.";
    case RefusalCode.PAIRING_REFUSED:
      return "Le nom, le code de sécurité ou le code d'invitation ne convient pas.";
    case RefusalCode.NEST_EXISTS:
      return "Le nid existe déjà : rejoins-le.";
    case RefusalCode.NEST_FULL:
      return "Le nid est plein : retire d'abord un appareil.";
    case RefusalCode.NAME_TAKEN:
      return "Une personne du nid porte déjà ce nom : choisis un surnom ou un autre nom.";
    case RefusalCode.LAST_ADMIN_DEVICE:
      return "C'est le dernier appareil du super admin : il reste dans le nid.";
    case RefusalCode.WRONG_SECURITY_CODE:
      return "Le code de sécurité ne convient pas.";
    case RefusalCode.SETUP_NETWORK:
      return "Le babyphone est sur son propre Wi-Fi : aucune alerte ne peut partir. Choisis un réseau.";
    case RefusalCode.NETWORK_IN_USE:
      return "Le babyphone utilise ce réseau : il le garde.";
    case RefusalCode.NETWORK_KNOWN:
      return "Ce réseau est déjà enregistré : supprime-le pour changer son mot de passe.";
    case RefusalCode.NETWORK_BUSY:
      return "Le babyphone s'occupe déjà de son réseau : réessaie dans un instant.";
    case RefusalCode.NETWORK_UNAVAILABLE:
      return "Le réseau du babyphone ne répond pas.";
    case RefusalCode.SETUP_WIFI_CLOSED:
      return "Cette page ne sert que sur le Wi-Fi du babyphone.";
    default: {
      const unhandled: never = code;
      return unhandled;
    }
  }
}

/** The sentence the parents read for the `code` of a refusal (provisional wording, reworked in lot 12). */
export function refusalText(code: string): string {
  if (isRefusalCode(code)) {
    return textOfRefusalCode(code);
  }
  if (code === NOT_FOUND_CODE) {
    return "Introuvable : la liste a peut-être changé.";
  }
  if (code === TOO_MANY_REQUESTS_CODE) {
    return "Trop de demandes, réessaie dans quelques secondes.";
  }
  return GENERIC_TEXT;
}
