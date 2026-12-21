import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

type SiteIconProps = { className?: string; label?: string };

/** Monochrome 24x24 site mark with the props and defaults of `AnilistIcon`. */
function SiteIcon({ className, label, children }: SiteIconProps & { children: ReactNode }) {
  return (
    <svg
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
      viewBox="0 0 24 24"
      fill="currentColor"
      className={cn("size-3.5 shrink-0", className)}
    >
      {children}
    </svg>
  );
}

/**
 * IMDb wordmark, the letters of the Simple Icons 16.41.0 path (https://simpleicons.org/?q=imdb)
 * scaled up to the full width, without the surrounding box, so they stay legible at 14 px.
 */
export function ImdbIcon(props: SiteIconProps) {
  return (
    <SiteIcon {...props}>
      <path fillRule="evenodd" d="M2.628 7.214v9.573H.15V7.214h2.477zm8.498 0v9.573H8.965v-6.462l-.872 6.462H6.55l-.908-6.32-.009 6.32h-2.168V7.214h3.208c.097 .582 .194 1.26 .3 2.045l.353 2.433 .573-4.478h3.226zm3.87 1.728c.096 .053 .159 .14 .184 .264 .036 .124 .045 .405 .045 .837v3.711c0 .635-.045 1.023-.124 1.164-.079 .15-.3 .22-.652 .22V8.853c.265 0 .449 .027 .547 .089zm-.027 7.845c.591 0 1.041-.034 1.332-.096 .3-.062 .547-.176 .74-.344 .202-.158 .343-.387 .423-.678 .079-.291 .133-.864 .133-1.719v-3.358c0-.908-.035-1.517-.096-1.825-.053-.308-.186-.591-.406-.837-.22-.256-.546-.432-.969-.547-.415-.105-1.11-.167-2.3-.167h-1.852v9.573h2.997zm6.682-2.318c0 .458-.026 .749-.071 .872-.043 .123-.246 .185-.396 .185-.141 0-.247-.062-.291-.176-.053-.115-.079-.388-.079-.811v-2.531c0-.432 .026-.705 .071-.811 .044-.105 .141-.159 .282-.159 .15 0 .352 .054 .405 .185 .053 .123 .079 .388 .079 .784v2.46zm-3.217-7.255v9.573h2.23l.15-.608c.202 .246 .423 .432 .67 .555 .238 .115 .599 .176 .881 .176 .396 0 .732-.097 1.014-.308 .281-.203 .467-.45 .546-.732 .071-.282 .115-.706 .115-1.279v-2.688c0-.573-.018-.952-.045-1.129-.026-.176-.096-.362-.22-.547-.133-.185-.317-.326-.555-.432-.238-.096-.52-.15-.855-.15-.282 0-.644 .062-.89 .167-.239 .115-.459 .291-.661 .521V7.214h-2.38z" />
    </SiteIcon>
  );
}

/** AniDB favicon, "ani" over "DB", drawn by hand (AniDB is not on Simple Icons). */
export function AnidbIcon(props: SiteIconProps) {
  return (
    <SiteIcon {...props}>
      <path d="M4.72 1.479a4.322 4.322 0 0 1 0 8.645 4.322 4.322 0 0 1 0-8.645Zm0 2.73a1.592 1.592 0 0 0 0 3.185 1.592 1.592 0 0 0 0-3.185Zm1.592-1.592h2.73v7.507H6.313ZM10.635 1.479h2.73v8.645H10.635Zm0 4.322a4.322 4.322 0 0 1 8.645 0v4.322h-2.73V5.801a1.592 1.592 0 0 0-3.185 0ZM20.872 0h2.73v2.502H20.872Zm0 3.981h2.73v6.142H20.872ZM.626 12.626h4.095a5.687 5.687 0 0 1 0 11.374H.626Zm2.73 2.73V21.27h1.365a2.957 2.957 0 0 0 0-5.915Zm9.1-2.73h5.46a3.526 3.526 0 0 1 0 7.052h-5.46Zm2.73 2.73v1.592h2.73a.796 .796 0 0 0 0-1.592Zm-2.73 1.592H18.597a3.526 3.526 0 0 1 0 7.052h-6.142Zm2.73 2.73V21.27h3.412a.796 .796 0 0 0 0-1.592Z" />
    </SiteIcon>
  );
}

/** MyAnimeList logo, path taken from Simple Icons 16.41.0 (https://simpleicons.org/?q=myanimelist). */
export function MyAnimeListIcon(props: SiteIconProps) {
  return (
    <SiteIcon {...props}>
      <path d="M14.921 6.479c-.82 0-3.683 0-4.947 3.156-.662 1.652-.986 4.812.876 7.886l1.934-1.41s-.767-1.095-1.083-3.191h2.897l.022 3.19h2.604V8.835h-2.581v2.043l-2.46-.023s.413-2.408 2.877-2.336h2.454l-.572-2.04ZM0 6.528v9.624h2.348v-5.84l2.031 2.664 2.047-2.652v5.828h2.336V6.528H6.437L4.368 9.474 2.31 6.528Zm18.447.022v9.583h5.022L24 14.09h-3.232V6.55Z" />
    </SiteIcon>
  );
}

/**
 * KeyFrame Staff List favicon's "KF", without its box,
 * drawn by hand (the site is not on Simple Icons).
 */
export function KeyframeIcon(props: SiteIconProps) {
  return (
    <SiteIcon {...props}>
      <path d="M0 3.278h4.123v6.978l5.075-6.978h4.758l-6.185 8.088 6.661 9.357H9.515l-4.599-6.502-.793 .952v5.551H0ZM15.753 3.278h8.247v3.806h-4.123v3.33h3.648v3.648h-3.648v6.661H15.753Z" />
    </SiteIcon>
  );
}
