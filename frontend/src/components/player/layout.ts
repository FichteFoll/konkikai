/** Maximum width shared by the main layout and the large sheets. */
export const APP_MAX_WIDTH = "max-w-6xl xl:max-w-[96rem]";

/** Remote clients switch from the narrow to the wide layout here (Tailwind's `md`). */
export const WIDE_LAYOUT_QUERY = "(min-width: 48rem)";

/** Size of the large bottom sheets: a fixed height, and at most as wide as the app. */
export const LARGE_SHEET_CLASS = `mx-auto flex h-[85dvh] flex-col overflow-hidden md:h-[75dvh] min-[72rem]:max-xl:border-x min-[96rem]:border-x ${APP_MAX_WIDTH}`;
