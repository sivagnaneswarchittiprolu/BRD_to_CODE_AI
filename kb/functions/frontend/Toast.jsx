// name: useToast
// layer: frontend
// purpose: Minimal toast notification hook that auto-dismisses.
import { useState, useCallback } from "react";
export function useToast(timeout = 3000) {
  const [message, setMessage] = useState(null);
  const show = useCallback((m) => {
    setMessage(m); setTimeout(() => setMessage(null), timeout);
  }, [timeout]);
  return { message, show };
}
