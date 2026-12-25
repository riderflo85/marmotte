import { waitText } from "./waitText.ts";

/** Too many wrong codes: said once, then the time left to wait. */
export function TooManyTries({ seconds, className }: { seconds: number; className?: string }) {
  return (
    <>
      <p role="alert" className={className}>
        Trop d'essais.
      </p>
      {/* Outside the alert: a screen reader must not read each second. */}
      <p>{`Nouvel essai possible dans ${waitText(seconds)}.`}</p>
    </>
  );
}
