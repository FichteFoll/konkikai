import { createLucideIcon } from "lucide-react";

/** Lucide's `ListPlus` with the plus on the last line: adds at the end of the list. */
export const ListPlusEnd = createLucideIcon("list-plus-end", [
  ["path", { d: "M16 5H3", key: "first-line" }],
  ["path", { d: "M16 12H3", key: "second-line" }],
  ["path", { d: "M11 19H3", key: "last-line" }],
  ["path", { d: "M18 16v6", key: "plus-vertical" }],
  ["path", { d: "M21 19h-6", key: "plus-horizontal" }],
]);
