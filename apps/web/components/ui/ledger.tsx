import type {
  AnchorHTMLAttributes,
  ButtonHTMLAttributes,
  HTMLAttributes,
  ReactNode,
} from "react";

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

const BUTTON_BASE =
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-sm border px-4 py-2 font-mono text-[0.68rem] font-semibold uppercase tracking-[0.16em] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50";

const BUTTON_VARIANTS = {
  primary: "border-accent bg-accent text-paper hover:border-accent-strong hover:bg-accent-strong",
  secondary: "border-rule bg-paper/70 text-ink hover:border-ink-soft/60 hover:bg-paper-deep/70",
  quiet: "border-transparent bg-transparent text-ink-soft hover:border-rule hover:text-ink",
} as const;

export type ButtonVariant = keyof typeof BUTTON_VARIANTS;

export function Button({
  variant = "primary",
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }): React.JSX.Element {
  return <button type={type} className={cx(BUTTON_BASE, BUTTON_VARIANTS[variant], className)} {...props} />;
}

export function ButtonLink({
  variant = "primary",
  className,
  ...props
}: AnchorHTMLAttributes<HTMLAnchorElement> & { variant?: ButtonVariant }): React.JSX.Element {
  return <a className={cx(BUTTON_BASE, BUTTON_VARIANTS[variant], className)} {...props} />;
}

export const FIELD_CONTROL_CLASS =
  "mt-2 w-full rounded-sm border border-rule bg-paper/80 px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-soft/60";

const BADGE_TONES = {
  neutral: "border-rule bg-paper-deep/60 text-ink-soft",
  accent: "border-accent/30 bg-accent/10 text-accent",
  success: "border-success/30 bg-success/10 text-success",
  warning: "border-stamp/35 bg-stamp/10 text-stamp",
  danger: "border-danger/30 bg-danger/10 text-danger",
} as const;

export type BadgeTone = keyof typeof BADGE_TONES;

export function Badge({
  tone = "neutral",
  className,
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }): React.JSX.Element {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[0.6rem] font-semibold uppercase tracking-[0.14em]",
        BADGE_TONES[tone],
        className,
      )}
      {...props}
    />
  );
}

const STATUS_TONES: Record<string, string> = {
  draft: "border-stamp/35 bg-stamp/10 text-stamp",
  active: "border-success/35 bg-success/10 text-success",
  review: "border-accent/35 bg-accent/10 text-accent",
  closed: "border-ink-soft/30 bg-ink/5 text-ink-soft",
};

export function StatusBadge({ status }: { status: string }): React.JSX.Element {
  return (
    <span
      data-status={status}
      className={cx(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[0.6rem] font-semibold uppercase tracking-[0.14em]",
        STATUS_TONES[status] ?? "border-rule bg-paper-deep/60 text-ink-soft",
      )}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {status}
    </span>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  titleTestId,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  titleTestId?: string;
}): React.JSX.Element {
  return (
    <div className="flex flex-col gap-6 border-b border-rule/80 pb-7 sm:flex-row sm:items-end sm:justify-between">
      <div className="max-w-2xl">
        {eyebrow ? <p className="ledger-kicker">{eyebrow}</p> : null}
        <h1
          data-testid={titleTestId}
          className="mt-2 font-display text-4xl leading-[1.05] tracking-[-0.02em] text-ink sm:text-5xl"
        >
          {title}
        </h1>
        {description ? (
          <p className="mt-3 max-w-xl text-base leading-7 text-ink-soft">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-3">{actions}</div> : null}
    </div>
  );
}

export function PanelHeader({
  eyebrow,
  title,
  description,
  actions,
  titleId,
  className,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  titleId?: string;
  className?: string;
}): React.JSX.Element {
  return (
    <div
      className={cx(
        "flex flex-wrap items-start justify-between gap-4 border-b border-rule px-5 py-4 sm:px-6",
        className,
      )}
    >
      <div className="min-w-0">
        {eyebrow ? <p className="ledger-kicker">{eyebrow}</p> : null}
        <h2
          id={titleId}
          className="mt-1 font-display text-2xl leading-tight tracking-[-0.01em] text-ink"
        >
          {title}
        </h2>
        {description ? (
          <p className="mt-1.5 max-w-xl text-sm leading-6 text-ink-soft">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function Field({
  label,
  htmlFor,
  hint,
  children,
  className,
}: {
  label: string;
  htmlFor: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}): React.JSX.Element {
  return (
    <div className={className}>
      <label
        htmlFor={htmlFor}
        className="font-mono text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-ink"
      >
        {label}
      </label>
      {children}
      {hint ? (
        <p id={`${htmlFor}-hint`} className="mt-2 text-xs leading-5 text-ink-soft">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function LedgerPanel({
  className,
  ...props
}: HTMLAttributes<HTMLElement>): React.JSX.Element {
  return (
    <section
      className={cx("rounded-sm border border-rule bg-paper/65 shadow-ledger", className)}
      {...props}
    />
  );
}
