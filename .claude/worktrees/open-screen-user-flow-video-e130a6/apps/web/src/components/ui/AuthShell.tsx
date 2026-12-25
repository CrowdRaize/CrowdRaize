import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import logo from "@/assets/crowdraise-logo-white.png";
import { cn } from "@/lib/cn";

export type BrandPoint = { icon: LucideIcon; title: string; text: string };

/**
 * Split-screen authentication shell from the Stitch design system: equal 50/50 split on desktop with a deep-navy
 * brand panel (6 columns) and a #F5F7FB form panel (6 columns); stacked on mobile with a compact brand header.
 */
export function AuthShell({ headline, intro, points, footnote, children, width = "max-w-[500px]" }: { headline?: string; intro: string; points?: BrandPoint[]; footnote?: string; children: ReactNode; width?: string }) {
  return (
    <div className="grid min-h-screen grid-cols-1 lg:h-screen lg:grid-cols-12 lg:overflow-hidden">
      <aside className="flex min-w-0 flex-col justify-between gap-gutter-md bg-deep-navy p-gutter-lg text-on-navy lg:col-span-6 lg:h-screen lg:overflow-y-auto lg:px-12 lg:py-8 xl:px-16 xl:py-10">
        {headline && (
          <a href="/login" aria-label="CrowdRaise home" className="inline-flex w-fit items-center">
            <img src={logo} alt="CrowdRaise" className="h-9 w-auto object-contain lg:h-10" />
          </a>
        )}
        <div className={cn("my-auto flex flex-col gap-gutter-lg py-gutter-sm lg:gap-6", !headline && "lg:gap-8 lg:pb-8")}>
          <div className={cn("flex flex-col", headline ? "gap-gutter-sm lg:gap-4" : "items-center gap-5 text-center lg:gap-7")}>
            {headline ? (
              <h1 className="text-balance font-display text-display-lg-mobile font-extrabold tracking-[-0.75px] text-on-navy lg:text-[42px] lg:leading-[48px] xl:text-[48px] xl:leading-[54px]">{headline}</h1>
            ) : (
              <h1 className="w-full max-w-[22rem] lg:max-w-xl">
                <a href="/login" className="block">
                  <img src={logo} alt="CrowdRaise" width={720} height={164} className="h-auto w-full" />
                </a>
              </h1>
            )}
            <p className={cn(
              "text-pretty text-body-lg text-on-navy-muted",
              headline
                ? "max-w-2xl lg:text-[17px] lg:leading-[26px] xl:text-[18px] xl:leading-[27px]"
                : "max-w-lg lg:-mx-8 lg:max-w-none lg:self-stretch lg:text-[clamp(0.8125rem,0.94vw,1.0625rem)] lg:leading-relaxed xl:-mx-12",
            )}>{intro}</p>
          </div>
          {points && (
            <ul className={cn("hidden flex-col gap-gutter-md border-t border-surface-navy-hover pt-gutter-md lg:flex lg:gap-5 lg:pt-5", !headline && "lg:gap-6 lg:pt-6 xl:gap-7")}>
              {points.map(({ icon: Icon, title, text }) => (
                <li key={title} className="flex items-start gap-gutter-md">
                  <Icon className={cn("mt-0.5 h-6 w-6 shrink-0 text-electric-blue", !headline && "xl:h-7 xl:w-7")} aria-hidden="true" />
                  <div>
                    <p className={cn("font-label text-label-lg text-on-navy lg:text-[16px] lg:leading-[22px] xl:text-[17px] xl:leading-[24px]", !headline && "lg:text-[17px] lg:leading-6 xl:text-[19px] xl:leading-7")}>{title}</p>
                    <p className={cn("mt-0.5 text-body-md text-on-navy-muted lg:text-[14px] lg:leading-[20px] xl:text-[15px] xl:leading-[22px]", !headline && "mt-1 lg:text-[15px] lg:leading-[22px] xl:text-[16px] xl:leading-6")}>{text}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <footer className="hidden items-center justify-between border-t border-surface-navy-hover pt-gutter-md text-body-sm text-on-navy-muted lg:flex lg:text-body-md">
          <span>{footnote ?? "USD settlement • Milestone releases"}</span>
          <span>CrowdRaise</span>
        </footer>
      </aside>
      <main className="flex min-w-0 flex-col items-center bg-surface p-gutter-md sm:p-gutter-xl lg:col-span-6 lg:h-screen lg:overflow-y-auto">
        <div className={`my-auto flex w-full ${width} flex-col gap-gutter-md`}>{children}</div>
      </main>
    </div>
  );
}

export function AuthCard({ badge, title, description, children, footer }: { badge?: string; title: string; description?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <section className="flex flex-col gap-gutter-lg rounded-lg border border-outline-variant bg-surface-card p-gutter-lg shadow-card sm:p-gutter-xl">
      <header className="flex flex-col gap-gutter-xs">
        {badge && <span className="inline-flex w-fit items-center rounded-full bg-primary-container px-2.5 py-0.5 font-label text-label-md text-on-primary-container">{badge}</span>}
        <h2 className="mt-1 font-headline text-headline-lg text-on-surface">{title}</h2>
        {description && <p className="text-body-md text-on-surface-muted">{description}</p>}
      </header>
      {children}
      {footer && <footer className="flex items-center justify-between border-t border-outline-variant pt-gutter-md text-body-sm">{footer}</footer>}
    </section>
  );
}
