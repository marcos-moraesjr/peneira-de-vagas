export type Direction = "asc" | "desc";
export type SortState<Column extends string> = { column: Column; direction: Direction } | null;

/** Clique na mesma coluna: direção inicial → inversa → sem ordenação (volta à ordem padrão). */
export function nextSort<Column extends string>(current: SortState<Column>, column: Column, first: Direction): SortState<Column> {
  if (current?.column !== column) return { column, direction: first };
  return current.direction === first ? { column, direction: first === "asc" ? "desc" : "asc" } : null;
}
