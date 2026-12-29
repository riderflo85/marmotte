import type { NestOut, NetworksOut, PhoneOut, PreferencesOut, StateOut } from "../api/generated";

/**
 * `T` with every field optional, down to the fields of the objects inside it. An array is given whole: its elements are
 * not made partial (a list of recipients is replaced, not merged).
 */
export type DeepPartial<T> = T extends readonly unknown[]
  ? T
  : T extends object
    ? { [Key in keyof T]?: DeepPartial<T[Key]> }
    : T;

/** A state of the babyphone in the setup, with a working camera and microphone, in service for nobody. */
function setupState(): StateOut {
  return {
    mode: "setup",
    service: "none",
    countdown_remaining_s: null,
    startup_remaining_s: null,
    camera: { status: "ok", day_night: "day", failure_accepted: false, last_image_age_s: null },
    mic: { status: "ok", level_db: -50, warning: "none" },
    mic_test: { state: "idle", remaining_s: null },
    network: { status: "ok", link: "ethernet", ssid: null, band: null, internet_lost: false },
    certificate: { expires_in_days: 60, renewal_late: false },
    detection: { status: "ok", warning: "none" },
    sending: { status: "ok", warning: "none" },
    climate: { temperature_c: 19.4, temperature_level: "green", humidity: 48, humidity_level: "green", age_s: 0 },
    board: { temperature_c: 52, hot: false },
    clock_synced: true,
    last_repaired: null,
    reboot_allowed: false,
    recipients: [],
    sieste_blocked_by: [],
    silent_blocked_by: [],
    version: "0.0.0-test",
  };
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** `overrides` laid over `base`: the objects are merged field by field, anything else (array, `null`) is replaced. */
function merge<T>(base: T, overrides: DeepPartial<T> | undefined): T {
  if (overrides === undefined) {
    return base;
  }
  if (!isPlainObject(base) || !isPlainObject(overrides)) {
    return overrides as T;
  }
  const result: Record<string, unknown> = { ...base };
  for (const [key, value] of Object.entries(overrides)) {
    if (value !== undefined) {
      result[key] = merge(base[key], value);
    }
  }
  return result as T;
}

/**
 * A complete state of the babyphone for a test: by default the setup, nothing launched. `overrides` changes what the
 * test needs, field by field (`makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } })`).
 *
 * The default is a `StateOut`: a field added to the API is missing here, and `tsc` says so.
 */
export function makeState(overrides: DeepPartial<StateOut> = {}): StateOut {
  return merge<StateOut>(setupState(), overrides);
}

/** A phone of the list of recipients: it receives the alerts, with a valid subscription, unless `overrides` says not. */
export function makePhone(overrides: Partial<PhoneOut> = {}): PhoneOut {
  return {
    id: 1,
    name: "Téléphone",
    person_id: 1,
    last_seen_at: "2026-12-01T12:00:00.000Z",
    receives_alerts: true,
    subscription_valid: true,
    ...overrides,
  };
}

/** The nest as the device `phone_id` reads it (`GET /api/nest`), `overrides` change what the test needs. */
export function makeNest(overrides: Partial<NestOut> = {}): NestOut {
  return {
    name: "Test burrow",
    people: [{ id: 1, name: "Parent A", is_admin: true }],
    phone_id: 1,
    person_id: 1,
    is_admin: true,
    ...overrides,
  };
}

/** The settings of the babyphone: a pause of 120 s and a countdown of 45 s, `overrides` change what the test needs. */
export function makePreferences(overrides: Partial<PreferencesOut> = {}): PreferencesOut {
  return {
    sensitivity: "medium",
    anti_burst_pause_s: 120,
    camera_on_demand: false,
    day_night: "day",
    temperature_offset_c: 0,
    countdown_s: 45,
    ...overrides,
  };
}

/** The networks of a babyphone that saved none (`GET /api/networks`), `overrides` change what the test needs. */
export function makeNetworks(overrides: Partial<NetworksOut> = {}): NetworksOut {
  return { saved: [], setup_open: false, joining: null, last_failure: null, ...overrides };
}
