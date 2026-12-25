/** Why a device cannot be removed, as the list and the confirmation say it. */
export const BLOCK_REASONS = {
  last_admin_device: "Dernier appareil du super admin : il reste dans le nid.",
  last_recipient: "Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service.",
} as const;
