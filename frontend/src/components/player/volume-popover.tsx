import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { VolumeControl } from "@/components/player/volume-control";
import { volumeIcon } from "@/lib/player/volume-icon";

export function VolumePopover({
  volume,
  muted,
  onChange,
  onToggleMute,
}: {
  volume: number;
  muted: boolean;
  onChange: (value: number) => void;
  onToggleMute: () => void;
}) {
  const Icon = volumeIcon(muted ? 0 : volume);

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="Volume"
          className="inline-flex size-12 items-center justify-center rounded-full text-muted-foreground transition-[background-color,color] duration-150 hover:bg-secondary hover:text-foreground"
        >
          <Icon className="size-6" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" align="end">
        <VolumeControl
          orientation="vertical"
          volume={volume}
          muted={muted}
          onChange={onChange}
          onToggleMute={onToggleMute}
        />
      </PopoverContent>
    </Popover>
  );
}
