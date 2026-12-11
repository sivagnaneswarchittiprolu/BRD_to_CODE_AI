// name: useFetch
// layer: frontend
// purpose: Fetch JSON from a URL with loading and error state.
import { useEffect, useState } from "react";
export function useFetch(url) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  useEffect(() => {
    let ok = true;
    fetch(url).then((r) => r.json())
      .then((d) => ok && setData(d))
      .catch((e) => ok && setError(e))
      .finally(() => ok && setLoading(false));
    return () => { ok = false; };
  }, [url]);
  return { data, loading, error };
}
