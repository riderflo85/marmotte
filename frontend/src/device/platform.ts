/** The kinds of device the first launch tells apart: what each needs for the notifications is not the same. */
export type PlatformKind = "iphone" | "ipad" | "android" | "desktop";

/** What the app knows of the device it runs on. */
export type Platform = {
  /** The kind of device. */
  kind: PlatformKind;
  /** Whether the app runs as an installed app (opened from its icon), not in a tab of the browser. */
  installed: boolean;
  /** Whether it is an iPhone or an iPad where the app is not installed: Safari has no Web Push in a tab. */
  iosNotInstalled: boolean;
};

/** What the detection reads of `matchMedia`: only whether a query matches. */
type MatchMedia = (query: string) => Pick<MediaQueryList, "matches">;

/**
 * The media query that is true for an app opened from its icon (installed), on Chrome, Firefox, Safari of a Mac…
 *
 * https://developer.mozilla.org/en-US/docs/Web/CSS/@media/display-mode
 */
const STANDALONE_QUERY = "(display-mode: standalone)";

/**
 * Whether the page was opened from the icon of the home screen of an iPhone or an iPad. Only Safari of iOS has this
 * property of `navigator`: Apple documents it, MDN has no page for it (and the types of TypeScript lack it).
 *
 * https://developer.apple.com/documentation/webkitjs/safari_html_reference/navigator
 */
function isIosStandalone(nav: Navigator): boolean {
  return (nav as Navigator & { standalone?: boolean }).standalone === true;
}

/** The kind of device, from the identifier of the browser and its touch screen. */
function detectKind(nav: Navigator): PlatformKind {
  const agent = nav.userAgent;
  if (/iPhone|iPod/.test(agent)) {
    return "iphone";
  }
  // An iPad since iPadOS 13 presents itself as a Mac: only its touch screen tells it from one.
  // https://developer.mozilla.org/en-US/docs/Web/API/Navigator/maxTouchPoints
  if (/iPad/.test(agent) || (/Macintosh/.test(agent) && nav.maxTouchPoints > 1)) {
    return "ipad";
  }
  if (/Android/.test(agent)) {
    return "android";
  }
  return "desktop";
}

/**
 * Tells what kind of device this is, and whether the app is installed on it. `nav` and `matchMedia` are those of the
 * page; a test gives its own.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/userAgent
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/matchMedia
 */
export function detectPlatform(nav: Navigator, matchMedia: MatchMedia): Platform {
  const kind = detectKind(nav);
  const installed = matchMedia(STANDALONE_QUERY).matches || isIosStandalone(nav);
  return { kind, installed, iosNotInstalled: (kind === "iphone" || kind === "ipad") && !installed };
}

/** The platform of the page: `detectPlatform` with the `navigator` and the `matchMedia` of the browser, if it has one. */
export function detectCurrentPlatform(): Platform {
  const matchMedia: MatchMedia =
    typeof window.matchMedia === "function" ? (query) => window.matchMedia(query) : () => ({ matches: false });
  return detectPlatform(navigator, matchMedia);
}

/**
 * Whether the nest must be created (and the super admin come back) from the installed app: on a phone or a tablet, the
 * super admin must not be left outside once the app is installed. On a computer the browser is enough.
 */
export function mustInstallToOwn(platform: Platform): boolean {
  return platform.kind !== "desktop" && !platform.installed;
}

/** The name proposed for a device of this kind, which the parent can change. */
export function defaultDeviceName(kind: PlatformKind): string {
  switch (kind) {
    case "iphone":
      return "iPhone";
    case "ipad":
      return "iPad";
    case "android":
      return "Android";
    case "desktop":
      return "PC";
  }
}
