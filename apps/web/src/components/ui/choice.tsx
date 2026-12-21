import { Checkbox as C } from "@base-ui/react/checkbox";
import { Radio } from "@base-ui/react/radio";
import { RadioGroup as RG } from "@base-ui/react/radio-group";
import { Check } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Checkbox({
  checked,
  onCheckedChange,
  disabled,
  label,
  description,
}: {
  checked: boolean;
  onCheckedChange: (v: boolean) => void;
  disabled?: boolean;
  label: ReactNode;
  description?: ReactNode;
}) {
  return (
    <label className={cn("flex items-start gap-3 rounded-md py-1.5", disabled ? "opacity-60" : "cursor-pointer")}>
      <C.Root
        checked={checked}
        onCheckedChange={(v) => onCheckedChange(v)}
        disabled={disabled}
        className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-border-strong bg-panel text-primary-foreground transition-colors duration-150 data-checked:border-primary data-checked:bg-primary"
      >
        <C.Indicator className="flex data-unchecked:hidden">
          <Check className="size-3" strokeWidth={3} aria-hidden />
        </C.Indicator>
      </C.Root>
      <span className="min-w-0">
        <span className="block text-sm text-foreground">{label}</span>
        {description && <span className="block text-[13px] text-muted-foreground">{description}</span>}
      </span>
    </label>
  );
}

export function RadioGroup({
  value,
  onValueChange,
  options,
  labelledBy,
}: {
  value: string;
  onValueChange: (v: string) => void;
  options: { value: string; label: ReactNode; description?: ReactNode; disabled?: boolean }[];
  labelledBy?: string;
}) {
  return (
    <RG value={value} onValueChange={(v) => onValueChange(v as string)} aria-labelledby={labelledBy} className="flex flex-col gap-1">
      {options.map((o) => (
        <label key={o.value} className={cn("flex items-start gap-3 py-1.5", o.disabled ? "opacity-60" : "cursor-pointer")}>
          <Radio.Root
            value={o.value}
            disabled={o.disabled}
            className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border border-border-strong bg-panel transition-colors duration-150 data-checked:border-primary"
          >
            <Radio.Indicator className="flex size-2 rounded-full bg-primary data-unchecked:hidden" />
          </Radio.Root>
          <span className="min-w-0">
            <span className="block text-sm text-foreground">{o.label}</span>
            {o.description && <span className="block text-[13px] text-muted-foreground">{o.description}</span>}
          </span>
        </label>
      ))}
    </RG>
  );
}
