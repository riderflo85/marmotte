import { type ReactNode, useEffect, useRef } from "react";

/**
 * The title of a step of the first launch. It takes the focus when it appears, for a screen reader: the button that led
 * there is gone. Give it a `key` where one title follows another at the same place.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
 */
export function StepTitle({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <h2 ref={ref} tabIndex={-1}>
      {children}
    </h2>
  );
}
