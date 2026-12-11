// name: Pagination
// layer: frontend
// purpose: Previous/next pagination controls with a page indicator.
export function Pagination({ page, pageCount, onChange }) {
  return (
    <div>
      <button disabled={page <= 1} onClick={() => onChange(page - 1)}>Prev</button>
      <span>{page} / {pageCount}</span>
      <button disabled={page >= pageCount} onClick={() => onChange(page + 1)}>Next</button>
    </div>
  );
}
