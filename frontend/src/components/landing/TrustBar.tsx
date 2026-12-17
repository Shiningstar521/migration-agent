import { PRINCIPLES } from "./landingData";

/** Design-principle strip with semantic icons, column dividers and larger type. */
export function TrustBar() {
  return (
    <section className="bg-linear-to-b from-bg/0 via-surface/60 to-bg/0">
      <div className="grid w-full gap-y-6 px-8 py-12 sm:grid-cols-2 lg:grid-cols-4">
        {PRINCIPLES.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.title}
              className="flex items-start gap-3 px-2 py-2 sm:px-5 lg:border-l lg:border-line lg:px-6 lg:first:border-l-0"
            >
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent">
                <Icon size={21} />
              </span>
              <div>
                <p className="text-[16px] font-semibold text-ink">{item.title}</p>
                <p className="mt-1.5 text-[13px] leading-6 text-ink2">{item.text}</p>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
