import type { SortState } from "../lib/sort";

type Props<Column extends string> = {
  label: string;
  column: Column;
  width: string;
  sort: SortState<Column>;
  onSort: (column: Column) => void;
};

export function CabecalhoOrdenavel<Column extends string>({ label, column, width, sort, onSort }: Props<Column>) {
  const direction = sort?.column === column ? sort.direction : null;
  return (
    <th scope="col" aria-sort={direction ? (direction === "asc" ? "ascending" : "descending") : "none"} className={`px-3 py-3 font-semibold ${width}`}>
      <button type="button" onClick={() => onSort(column)} className="flex items-center gap-1 uppercase hover:text-grafite-900">
        {label}
        <span aria-hidden className={direction ? "text-grafite-900" : "text-linha"}>
          {direction ? (direction === "asc" ? "▲" : "▼") : "↕"}
        </span>
      </button>
    </th>
  );
}
