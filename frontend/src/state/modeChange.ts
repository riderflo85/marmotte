import { Service, type StateOut } from "../api/generated";

/**
 * What a banner says when the mode of the babyphone changed without this device asking (another parent launched or
 * ended something): « Sieste lancée », « Surveillance terminée »… `null` when nothing was launched or ended.
 *
 * It follows the `service`, what the parents launched, and not the `mode`: the countdown of a sieste that ends, or a
 * babyphone that restarts in the middle of a sieste, are no news for a parent.
 */
export function modeChangeText(previous: StateOut, next: StateOut): string | null {
  if (previous.service === next.service) {
    return null;
  }
  switch (next.service) {
    case Service.SIESTE:
      return "Sieste lancée";
    case Service.SILENT:
      return "Surveillance lancée";
    case Service.NONE:
      return previous.service === Service.SIESTE ? "Sieste terminée" : "Surveillance terminée";
    default: {
      // A service added to the API breaks the build here, on `never`.
      const unknownService: never = next.service;
      return unknownService;
    }
  }
}
