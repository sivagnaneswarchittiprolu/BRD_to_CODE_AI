// name: Modal
// layer: frontend
// purpose: Accessible modal dialog rendered when open, with a close handler.
export function Modal({ open, onClose, children }) {
  if (!open) return null;
  return (
    <div role="dialog" aria-modal="true" onClick={onClose}>
      <div onClick={(e) => e.stopPropagation()}>{children}</div>
    </div>
  );
}
