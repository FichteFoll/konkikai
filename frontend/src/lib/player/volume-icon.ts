import { Volume1, Volume2, VolumeX } from "lucide-react";

export function volumeIcon(shown: number) {
  if (shown === 0) return VolumeX;
  return shown < 0.4 ? Volume1 : Volume2;
}
