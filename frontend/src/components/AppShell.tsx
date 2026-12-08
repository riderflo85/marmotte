import { Outlet } from "@tanstack/react-router";
import type { ReactNode } from "react";

import styles from "./AppShell.module.css";
import { NavBar } from "./NavBar.tsx";

type AppShellProps = {
  /** The banners of the app (connection, alarm, mode change…), shown under the header on every screen. */
  banners?: ReactNode;
};

/** The frame of every screen: the header, the banners, the screen of the current route and the nav bar. */
export function AppShell({ banners }: AppShellProps) {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <span className={styles.brand}>Marmotte</span>
      </header>
      <div className={styles.banners}>{banners}</div>
      <main className={styles.content}>
        {/* Shows the screen of the route that matches the address. */}
        {/* https://tanstack.com/router/latest/docs/framework/react/api/router/outletComponent */}
        <Outlet />
      </main>
      <NavBar />
    </div>
  );
}
