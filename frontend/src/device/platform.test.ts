import { describe, expect, it, onTestFinished, vi } from "vitest";

import {
  defaultDeviceName,
  detectCurrentPlatform,
  detectPlatform,
  mustInstallToOwn,
  type PlatformKind,
} from "./platform.ts";

const IPHONE_SAFARI =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";
/** An iPad since iPadOS 13 presents itself as a Mac. */
const MACINTOSH_SAFARI =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15";
const OLD_IPAD =
  "Mozilla/5.0 (iPad; CPU OS 12_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/12.1.2 Mobile/15E148 Safari/604.1";
const ANDROID_CHROME =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36";
const LINUX_FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0";

/** The part of `navigator` that the detection reads. `standalone` exists on Safari of iOS only. */
function fakeNavigator(fields: { userAgent: string; maxTouchPoints?: number; standalone?: boolean }): Navigator {
  return { maxTouchPoints: 0, ...fields } as unknown as Navigator;
}

/** A `matchMedia` where only `(display-mode: standalone)` can match. */
function fakeMatchMedia(standalone = false): (query: string) => MediaQueryList {
  return (query) => ({ matches: standalone && query === "(display-mode: standalone)" }) as MediaQueryList;
}

describe("detectPlatform", () => {
  it("iPhone in Safari not installed", () => {
    // GIVEN Safari of an iPhone, in a tab
    const navigator = fakeNavigator({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5, standalone: false });

    // WHEN the platform is detected
    // THEN it is an iPhone that is not installed: the notifications need the installation
    expect(detectPlatform(navigator, fakeMatchMedia())).toEqual({
      kind: "iphone",
      installed: false,
      iosNotInstalled: true,
    });
  });

  it("iPhone launched from its icon is installed", () => {
    // GIVEN an iPhone that says it runs as a home screen app (`navigator.standalone`)
    const navigator = fakeNavigator({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5, standalone: true });

    // WHEN the platform is detected
    // THEN it is installed, and needs nothing more
    expect(detectPlatform(navigator, fakeMatchMedia())).toEqual({
      kind: "iphone",
      installed: true,
      iosNotInstalled: false,
    });
  });

  it("iPad says Macintosh but is touch", () => {
    // GIVEN Safari of an iPad, which calls itself a Mac but has a touch screen
    const navigator = fakeNavigator({ userAgent: MACINTOSH_SAFARI, maxTouchPoints: 5 });

    // WHEN the platform is detected
    // THEN it is an iPad, not installed
    expect(detectPlatform(navigator, fakeMatchMedia())).toEqual({
      kind: "ipad",
      installed: false,
      iosNotInstalled: true,
    });
  });

  it("an iPad that says iPad is an iPad", () => {
    // GIVEN an iPad before iPadOS 13
    // WHEN the platform is detected
    // THEN it is an iPad
    expect(detectPlatform(fakeNavigator({ userAgent: OLD_IPAD, maxTouchPoints: 5 }), fakeMatchMedia()).kind).toBe(
      "ipad",
    );
  });

  it("Mac without touch is a desktop", () => {
    // GIVEN Safari of a Mac, with no touch screen
    const navigator = fakeNavigator({ userAgent: MACINTOSH_SAFARI, maxTouchPoints: 0 });

    // WHEN the platform is detected
    // THEN it is a desktop: no installation is asked for
    expect(detectPlatform(navigator, fakeMatchMedia())).toEqual({
      kind: "desktop",
      installed: false,
      iosNotInstalled: false,
    });
  });

  it("Android", () => {
    // GIVEN Chrome of an Android phone
    const navigator = fakeNavigator({ userAgent: ANDROID_CHROME, maxTouchPoints: 5 });

    // WHEN the platform is detected
    // THEN it is Android, which does not need the installation for the notifications
    expect(detectPlatform(navigator, fakeMatchMedia())).toEqual({
      kind: "android",
      installed: false,
      iosNotInstalled: false,
    });
  });

  it("installed by display mode", () => {
    // GIVEN an app installed from Chrome: the browser says its display mode is standalone
    const navigator = fakeNavigator({ userAgent: ANDROID_CHROME, maxTouchPoints: 5 });

    // WHEN the platform is detected
    // THEN it is installed
    expect(detectPlatform(navigator, fakeMatchMedia(true))).toEqual({
      kind: "android",
      installed: true,
      iosNotInstalled: false,
    });
  });

  it("a desktop browser is a desktop", () => {
    // GIVEN Firefox on Linux
    // WHEN the platform is detected
    // THEN it is a desktop
    expect(detectPlatform(fakeNavigator({ userAgent: LINUX_FIREFOX }), fakeMatchMedia()).kind).toBe("desktop");
  });

  it("default names", () => {
    // GIVEN each kind of device
    // WHEN the name to propose is asked for
    // THEN each has its own
    expect(defaultDeviceName("iphone")).toBe("iPhone");
    expect(defaultDeviceName("ipad")).toBe("iPad");
    expect(defaultDeviceName("android")).toBe("Android");
    expect(defaultDeviceName("desktop")).toBe("PC");
  });
});

describe("detectCurrentPlatform", () => {
  it("reads the browser of the page, and takes a browser without matchMedia as not installed", () => {
    // GIVEN the browser of the tests, without `matchMedia`
    vi.stubGlobal("matchMedia", undefined);
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });

    // WHEN the platform of the page is detected
    // THEN it is a desktop, not installed
    expect(detectCurrentPlatform()).toEqual({ kind: "desktop", installed: false, iosNotInstalled: false });
  });
});

describe("mustInstallToOwn", () => {
  it.each<{ kind: PlatformKind; installed: boolean; must: boolean }>([
    { kind: "iphone", installed: false, must: true },
    { kind: "iphone", installed: true, must: false },
    { kind: "ipad", installed: false, must: true },
    { kind: "ipad", installed: true, must: false },
    { kind: "android", installed: false, must: true },
    { kind: "android", installed: true, must: false },
    { kind: "desktop", installed: false, must: false },
    { kind: "desktop", installed: true, must: false },
  ])("$kind, installed $installed: $must", ({ kind, installed, must }) => {
    // GIVEN a device
    const iosNotInstalled = (kind === "iphone" || kind === "ipad") && !installed;

    // WHEN, THEN the super admin must use the installed app on a phone or a tablet, not on a computer
    expect(mustInstallToOwn({ kind, installed, iosNotInstalled })).toBe(must);
  });
});
