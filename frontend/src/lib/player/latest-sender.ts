/**
 * Keeps at most one `send` in flight and coalesces pushes made meanwhile
 * into the latest value, which follows once the flight settles
 * (unless it is `same` as the value that just flew).
 * Nothing is remembered while idle,
 * so a value changed elsewhere never blocks a later push.
 */
export function createLatestSender<T>(
  send: (value: T) => Promise<unknown>,
  same: (a: T, b: T) => boolean,
): (value: T) => void {
  let inFlight: { value: T } | null = null;
  let pending: { value: T } | null = null;

  const fly = (value: T) => {
    inFlight = { value };
    void send(value)
      .catch(() => undefined)
      .finally(() => {
        const next = pending;
        inFlight = null;
        pending = null;
        if (next && !same(next.value, value)) fly(next.value);
      });
  };

  return (value) => {
    if (inFlight) {
      pending = { value };
      return;
    }
    fly(value);
  };
}
