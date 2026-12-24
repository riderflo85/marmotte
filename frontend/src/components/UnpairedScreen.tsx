import { Link } from "@tanstack/react-router";

import styles from "./RouteProblems.module.css";

/** The screen of a device that was paired and that the babyphone no longer knows (F-47): how to come back. */
export function UnpairedScreen() {
  return (
    <div className={styles.problem}>
      <h1 className={styles.title}>Cet appareil n'est plus appairé</h1>
      <p>Pour revenir dans le nid :</p>
      <ul>
        <li>demande une invitation sur un appareil du nid ;</li>
        <li>super admin sans appareil : le code de l'étiquette et le code de sécurité ;</li>
        <li>en dernier recours : le bouton caché du boîtier, qui efface le nid.</li>
      </ul>
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      <Link to="/welcome" className={styles.action}>
        Appairer cet appareil
      </Link>
    </div>
  );
}
