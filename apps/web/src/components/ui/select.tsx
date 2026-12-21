import { Select as S } from "@base-ui/react/select";
import { Check, ChevronsUpDown } from "lucide-react";
import { cn } from "@/lib/utils";

export type Option = { value: string; label: string };

export function Select({
  id,
  value,
  onValueChange,
  options,
  placeholder,
  className,
  disabled,
  ariaLabel,
}: {
  id?: string;
  value: string | null;
  onValueChange: (v: string) => void;
  options: Option[];
  placeholder?: string;
  className?: string;
  disabled?: boolean;
  ariaLabel?: string;
}) {
  return (
    <S.Root
      items={options}
      value={value}
      onValueChange={(v) => v !== null && onValueChange(v as string)}
      disabled={disabled}
    >
      <S.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          "flex h-9 w-full items-center justify-between gap-2 rounded-md border border-border-strong bg-panel px-3 text-start text-sm text-foreground transition-colors duration-150 hover:bg-sunken focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring data-disabled:opacity-60",
          className,
        )}
      >
        <S.Value className="truncate data-placeholder:text-subtle-foreground" placeholder={placeholder} />
        <S.Icon className="text-subtle-foreground">
          <ChevronsUpDown className="size-4" aria-hidden />
        </S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Positioner className="z-50 outline-none" sideOffset={4} alignItemWithTrigger={false}>
          <S.Popup className="max-h-[min(var(--available-height),320px)] min-w-[var(--anchor-width)] overflow-y-auto rounded-md border border-border bg-panel p-1 text-sm text-foreground shadow-popover outline-none transition-opacity duration-100 data-ending-style:opacity-0 data-starting-style:opacity-0">
            <S.List>
              {options.map((o) => (
                <S.Item
                  key={o.value}
                  value={o.value}
                  className="grid cursor-default grid-cols-[1rem_1fr] items-center gap-2 rounded-[5px] px-2 py-1.5 outline-none select-none data-highlighted:bg-neutral-soft"
                >
                  <S.ItemIndicator className="col-start-1 text-primary">
                    <Check className="size-4" aria-hidden />
                  </S.ItemIndicator>
                  <S.ItemText className="col-start-2">{o.label}</S.ItemText>
                </S.Item>
              ))}
            </S.List>
          </S.Popup>
        </S.Positioner>
      </S.Portal>
    </S.Root>
  );
}
