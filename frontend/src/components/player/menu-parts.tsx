import { useMemo, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Copy, FolderInput } from "lucide-react";
import {
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuPortal,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Viewport coordinates of a tap or click. */
export type ClientPoint = { x: number; y: number };

/** Where a menu without a button opens: at `point`, which lies on `row`. */
export type MenuAnchor = { row: HTMLElement; point: ClientPoint };

/**
 * Stands in for the trigger button of a menu that opens at a clicked point.
 * It is an invisible element inside the row, so that the menu moves along when the list scrolls.
 */
export function PointMenuTrigger({ row, point }: MenuAnchor) {
  const offset = useMemo(() => {
    const rect = row.getBoundingClientRect();
    return { left: point.x - rect.left, top: point.y - rect.top };
  }, [row, point]);
  return createPortal(
    <DropdownMenuTrigger asChild>
      <span aria-hidden="true" className="pointer-events-none absolute size-0" style={offset} />
    </DropdownMenuTrigger>,
    row,
  );
}

/** Related menu entries, set apart by a line from the groups before; nothing while all are left out. */
export function MenuGroup({ children }: { children: ReactNode }) {
  return (
    <DropdownMenuGroup className="-mx-1 border-border px-1 empty:hidden [:not(:empty)~&]:mt-1 [:not(:empty)~&]:border-t [:not(:empty)~&]:pt-1">
      {children}
    </DropdownMenuGroup>
  );
}

/** "Move to ..." and "Copy to ...", each with a submenu of the sub-playlists `targets`. */
export function SendToMenuItems({
  targets,
  onSend,
}: {
  targets: readonly { id: string; name: string }[];
  onSend: (to: string, copy: boolean) => void;
}) {
  return ([false, true] as const).map((copy) => (
    <DropdownMenuSub key={copy ? "copy" : "move"}>
      <DropdownMenuSubTrigger className="gap-2">
        {copy ? <Copy className="size-3.5" /> : <FolderInput className="size-3.5" />}
        {copy ? "Copy to ..." : "Move to ..."}
      </DropdownMenuSubTrigger>
      {/* In a portal, so that the menu's clipping does not cut it off. */}
      <DropdownMenuPortal>
        {/* An overlay of the selection, so that picking a list does not clear it first. */}
        <DropdownMenuSubContent data-overlay className="w-52">
          {targets.map((list) => (
            <DropdownMenuItem key={list.id} onSelect={() => onSend(list.id, copy)}>
              <span className="truncate">{list.name}</span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuSubContent>
      </DropdownMenuPortal>
    </DropdownMenuSub>
  ));
}
