import { useCallback, useEffect, useState } from "react";

/** Load data now and again every `intervalMs`, or just once when it is null. */
export function usePolling<T>(
  load: () => Promise<T>,
  intervalMs: number | null,
) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<unknown>();
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    let current = true;
    const refresh = () => {
      void load().then(
        (loaded) => {
          if (current) {
            setData(loaded);
            setError(undefined);
          }
        },
        (failure: unknown) => {
          if (current) setError(failure);
        },
      );
    };
    refresh();
    const timer =
      intervalMs === null ? undefined : setInterval(refresh, intervalMs);
    return () => {
      current = false;
      clearInterval(timer);
    };
  }, [load, intervalMs, reloads]);

  const reload = useCallback(() => {
    setReloads((count) => count + 1);
  }, []);

  return { data, error, reload };
}
