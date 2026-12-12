import { Link } from "@tanstack/react-router";

import styles from "./NavBar.module.css";

/** The four main screens, in the order of the bar. */
const ITEMS = [
  { to: "/", label: "État" },
  { to: "/live", label: "Live" },
  { to: "/phones", label: "Téléphones" },
  { to: "/settings", label: "Réglages" },
] as const;

/** The bar at the bottom of the screen: one link to each main screen, the current one marked. */
export function NavBar() {
  return (
    <nav className={styles.nav} aria-label="Navigation principale">
      {ITEMS.map((item) => (
        // `Link` puts `aria-current="page"` on the link of the current screen, which the style reads.
        // https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent
        <Link key={item.to} to={item.to} className={styles.link}>
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
