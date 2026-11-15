export type Cour = "winter" | "spring" | "summer" | "fall";

const COURS: Cour[] = ["winter", "spring", "summer", "fall"];

export function courOf(date: Date): Cour {
  return COURS[Math.floor(date.getMonth() / 3)];
}

export function faviconHref(date: Date): string {
  return `/icons/konkikai-wheel-${courOf(date)}.svg`;
}
