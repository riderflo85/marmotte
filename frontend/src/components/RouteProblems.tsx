import { Link } from "@tanstack/react-router";

import styles from "./RouteProblems.module.css";

/**
 * What a parent reads when the address has no screen (a mistyped address, an old link): in French, with the way back to
 * the state. It is drawn inside the shell, so the nav bar is there too.
 */
export function NotFoundScreen() {
  return (
    <div className={styles.problem}>
      <h1 className={styles.title}>Cette page n'existe pas.</h1>
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      <Link to="/" className={styles.action}>
        Voir l'état
      </Link>
    </div>
  );
}

/**
 * What a parent reads when a screen fails to render, or when the code of a screen cannot be loaded (a new version was
 * installed while the app was open, the network fell): one sentence, and "Recharger", which loads the page again (the
 * only way out of a chunk that is no longer there). The message of the error is not for the parent: React keeps it in
 * the console.
 */
export function ErrorScreen() {
  return (
    <div className={styles.problem} role="alert">
      <h1 className={styles.title}>Un problème est survenu.</h1>
      {/* https://developer.mozilla.org/en-US/docs/Web/API/Location/reload */}
      <button type="button" className={styles.action} onClick={() => window.location.reload()}>
        Recharger
      </button>
    </div>
  );
}
