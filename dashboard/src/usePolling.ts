import { useEffect, useState } from "react";

/** Load data now and again every `intervalMs`, or just once when it is null. */
export function usePolling<T>(
  load: () => Promise<T>,
  intervalMs: number | null,
) {
  const [data, setData] = useState<T>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    const refresh = () => {
      void load().then(
        (loaded) => {
          if (current) {
            setData(loaded);
            setFailed(false);
          }
        },
        () => {
          if (current) setFailed(true);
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
  }, [load, intervalMs]);

  return { data, failed };
}
