import type { EventSourceLike } from "../state/stateStream.ts";

/**
 * An `EventSource` for the tests: it connects to nothing, and the test sends its messages with `emit`.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/EventSource
 */
export class FakeEventSource implements EventSourceLike {
  /** The values of `readyState`: the connection is being made (or made again), open, or closed for good. */
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;

  readonly url: string;
  readyState: number = FakeEventSource.CONNECTING;
  readonly #messageListeners = new Set<(event: MessageEvent) => void>();

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(url: string) {
    this.url = url;
  }

  addEventListener(type: "message", listener: (event: MessageEvent) => void): void {
    if (type === "message") {
      this.#messageListeners.add(listener);
    }
  }

  close(): void {
    this.readyState = FakeEventSource.CLOSED;
  }

  /**
   * Delivers a message: an object is sent as JSON, a string as it is (so a test can send what is not JSON).
   * A closed source delivers nothing, as the real one.
   *
   * https://developer.mozilla.org/en-US/docs/Web/API/EventSource/message_event
   */
  emit(data: unknown): void {
    if (this.readyState === FakeEventSource.CLOSED) {
      return;
    }
    this.readyState = FakeEventSource.OPEN;
    this.deliverLate(data);
  }

  /**
   * Delivers a message even if the source is closed: it simulates a message the browser had already queued when the
   * app closed the source. The app must ignore it, so a test calls it to prove that it does.
   */
  deliverLate(data: unknown): void {
    const event = new MessageEvent("message", { data: typeof data === "string" ? data : JSON.stringify(data) });
    for (const listener of [...this.#messageListeners]) {
      listener(event);
    }
  }

  /**
   * A failure the browser does not recover from (the server answers with something that is not a stream): the source
   * is closed, and it will not connect again by itself.
   *
   * https://developer.mozilla.org/en-US/docs/Web/API/EventSource/error_event
   */
  fail(): void {
    this.readyState = FakeEventSource.CLOSED;
  }
}

/**
 * A factory of `FakeEventSource` that keeps them: `instances` lists the sources opened so far, in order, so a test
 * counts them (`instances.length`) and talks to the last one (`instances.at(-1)`).
 */
export function fakeEventSources(): { instances: FakeEventSource[]; create: (url: string) => FakeEventSource } {
  const instances: FakeEventSource[] = [];
  return {
    instances,
    create(url) {
      const source = new FakeEventSource(url);
      instances.push(source);
      return source;
    },
  };
}
