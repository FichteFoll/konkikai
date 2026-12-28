import { useId, useRef, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { X } from "lucide-react";
import { APP_MAX_WIDTH } from "@/components/player/layout";
import { Button } from "@/components/ui/button";
import { SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

const ARROW_STEPS: Record<string, number> = {
  ArrowRight: 1,
  ArrowDown: 1,
  ArrowLeft: -1,
  ArrowUp: -1,
};

/**
 * Content of a `Sheet` with tabs: above the panel on narrow pages, at its left side otherwise.
 * The height is fixed, so that it does not jump between tabs.
 */
export function TabbedSheetContent<Id extends string>({
  title,
  closeLabel,
  tabsLabel,
  tabs,
  active,
  onSelect,
  onClose,
  rootRef,
  children,
}: {
  title: string;
  closeLabel: string;
  tabsLabel: string;
  tabs: readonly { id: Id; label: string }[];
  active: Id;
  /** Called only for another tab than the active one. */
  onSelect: (id: Id) => void;
  onClose: () => void;
  rootRef?: Ref<HTMLDivElement>;
  /** The panel of the active tab. */
  children: ReactNode;
}) {
  const tabRefs = useRef(new Map<Id, HTMLButtonElement>());
  const baseId = useId();
  const tabId = (id: Id) => `${baseId}-tab-${id}`;
  const panelId = `${baseId}-panel`;

  const select = (id: Id) => {
    if (id !== active) onSelect(id);
  };

  const onTabKeyDown = (event: KeyboardEvent) => {
    const step = ARROW_STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    const index = tabs.findIndex((tab) => tab.id === active);
    const next = tabs[(index + step + tabs.length) % tabs.length];
    select(next.id);
    tabRefs.current.get(next.id)?.focus();
  };

  return (
    <SheetContent
      side="bottom"
      className={cn(
        "mx-auto flex h-[85dvh] flex-col overflow-hidden p-0 pt-3 pb-safe md:h-[75dvh] min-[72rem]:max-xl:border-x min-[96rem]:border-x",
        APP_MAX_WIDTH,
      )}
    >
      <div ref={rootRef} className="flex min-h-0 flex-1 flex-col">
        <SheetHeader className="flex items-center justify-between gap-2 px-4 pb-2">
          <SheetTitle>{title}</SheetTitle>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={closeLabel}
            onClick={onClose}
          >
            <X className="size-5" />
          </Button>
        </SheetHeader>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <div
            role="tablist"
            aria-label={tabsLabel}
            className="flex shrink-0 gap-2 overflow-x-auto border-b border-border px-4 pb-3 md:w-52 md:flex-col md:gap-1 md:overflow-x-visible md:overflow-y-auto md:border-r md:border-b-0 md:px-3 md:pb-4"
            onKeyDown={onTabKeyDown}
          >
            {tabs.map((tab) => {
              const selected = tab.id === active;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    if (el) tabRefs.current.set(tab.id, el);
                    else tabRefs.current.delete(tab.id);
                  }}
                  id={tabId(tab.id)}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={panelId}
                  tabIndex={selected ? 0 : -1}
                  className={cn(
                    "h-9 shrink-0 rounded-full px-4 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-ring/70 focus-visible:outline-none md:rounded-md md:px-3 md:text-left",
                    selected
                      ? "bg-primary text-primary-foreground"
                      : "bg-secondary text-muted-foreground hover:text-foreground md:bg-transparent md:hover:bg-secondary",
                  )}
                  onClick={() => select(tab.id)}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Keyed by tab, so that switching starts at the top and unmounts the previous tab. */}
          <div
            key={active}
            id={panelId}
            role="tabpanel"
            aria-labelledby={tabId(active)}
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3 pb-4 md:px-6"
          >
            {children}
          </div>
        </div>
      </div>
    </SheetContent>
  );
}
