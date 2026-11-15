import { ChevronDown } from "lucide-react";
import type { PlayerId } from "@/lib/player/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

function labelFor(id: string) {
  const base = id.split(".")[0] ?? id;
  return base;
}

export function PlayerSwitcher({
  value,
  players,
  statuses,
  onChange,
}: {
  value: PlayerId;
  players: string[];
  statuses: Record<string, string>;
  onChange: (id: PlayerId) => void;
}) {
  const list = players.length > 0 ? players : [value];
  const currentLabel = labelFor(value);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="inline-flex h-11 min-w-0 max-w-[11rem] items-center gap-2 rounded-full bg-secondary px-3.5 text-sm font-medium"
        >
          <span
            className={cn(
              "size-1.5 shrink-0 rounded-full",
              statuses[value] === "Playing" ? "bg-playing" : "bg-fg-subtle",
            )}
          />
          <span className="truncate">{currentLabel}</span>
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel>Players</DropdownMenuLabel>
        {list.map((player) => (
          <DropdownMenuItem key={player} onSelect={() => onChange(player)}>
            <span
              className={cn(
                "size-1.5 shrink-0 rounded-full",
                statuses[player] === "Playing" ? "bg-playing" : "bg-fg-subtle",
              )}
            />
            <span className="flex min-w-0 flex-1 flex-col">
              <span>{labelFor(player)}</span>
              <span className="truncate text-xs text-muted-foreground">
                {player} · {statuses[player] ?? "—"}
              </span>
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
