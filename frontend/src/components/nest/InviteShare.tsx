import { useEffect, useRef, useState } from "react";

import { copyLink, type ShareDevice, shareImage, shareLink, type ShareResult, shareWays } from "../../device/share.ts";
import dialogStyles from "../ConfirmDialog.module.css";
import styles from "./Nest.module.css";
import { qrPng } from "./qrPng.ts";

/** « Partager » the address of the app, as the link or as its QR code; « Copier le lien » without a share sheet. */
export function InviteShare({ url }: { url: string }) {
  const [image, setImage] = useState<File | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const pending = useRef(false);
  const device: ShareDevice = navigator;
  const ways = shareWays(device, image);

  // Drawn before the tap: Safari refuses a share that waits for anything.
  useEffect(() => {
    let gone = false;
    void qrPng(url).then((file) => {
      if (!gone) {
        setImage(file);
      }
    });
    return () => {
      gone = true;
    };
  }, [url]);

  const hand = (sharing: () => Promise<ShareResult>, done: string | null, failed: string): void => {
    // A second tap while the sheet is open would be refused by the browser.
    if (pending.current) {
      return;
    }
    pending.current = true;
    setSaid(null);
    void sharing().then((result) => {
      pending.current = false;
      if (result === "failed") {
        setSaid({ ok: false, text: failed });
      } else if (done !== null) {
        setSaid({ ok: true, text: done });
      }
    });
  };
  const shareFailed = "Le partage n'a pas marché. Réessaie, ou recopie l'adresse affichée.";
  const link = (): void => hand(() => shareLink(device, url), null, shareFailed);

  return (
    <div className={styles.share}>
      {ways === "copy" ? (
        <button
          type="button"
          className={dialogStyles.cancel}
          onClick={() =>
            hand(
              () => copyLink(device, url),
              "Lien copié.",
              "Le lien n'a pas pu être copié : sélectionne l'adresse affichée.",
            )
          }
        >
          Copier le lien
        </button>
      ) : (
        <button
          type="button"
          className={dialogStyles.cancel}
          aria-expanded={ways === "choose" ? choosing : undefined}
          onClick={ways === "choose" ? () => setChoosing((open) => !open) : link}
        >
          Partager
        </button>
      )}
      {ways === "choose" && choosing && image !== null && (
        <div className={styles.row}>
          <button type="button" className={dialogStyles.cancel} onClick={link}>
            Le lien
          </button>
          <button
            type="button"
            className={dialogStyles.cancel}
            onClick={() => hand(() => shareImage(device, image), null, shareFailed)}
          >
            Le QR code
          </button>
        </div>
      )}
      {said !== null && (
        <p role={said.ok ? "status" : "alert"} className={said.ok ? undefined : styles.reason}>
          {said.text}
        </p>
      )}
    </div>
  );
}
