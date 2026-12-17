import { BENTO_CARDS } from "./landingData";

/** One full-width leading card above three equal supporting cards. */
export function FeatureBento() {
  const [featured, ...supporting] = BENTO_CARDS;
  const FeaturedIcon = featured.icon;
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="rounded-2xl border border-accent/40 bg-accent-soft/30 p-8 lg:col-span-3">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between lg:gap-10">
          <div className="flex items-start gap-5">
            <span className="inline-flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-accent text-bg">
              <FeaturedIcon size={22} />
            </span>
            <div>
              <h3 className="text-[20px] font-semibold text-ink">{featured.title}</h3>
              <p className="mt-2 max-w-2xl text-[13.5px] leading-7 text-ink2">{featured.text}</p>
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            {featured.highlights?.map((item) => (
              <span
                key={item}
                className="rounded-lg border border-accent/30 bg-surface/60 px-3 py-1.5 text-[12px] text-ink2"
              >
                {item}
              </span>
            ))}
          </div>
        </div>
      </div>

      {supporting.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.title}
            className="flex min-h-[200px] flex-col rounded-2xl border border-line bg-surface p-6"
          >
            <span className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-accent-soft text-accent">
              <Icon size={20} />
            </span>
            <h3 className="mt-5 text-[16px] font-semibold text-ink">{card.title}</h3>
            <p className="mt-3 flex-1 text-[13px] leading-7 text-ink2">{card.text}</p>
            <div className="mt-5 flex items-center gap-2 border-t border-line pt-4 text-[12px] text-accent">
              <span className="h-1.5 w-1.5 rounded-full bg-accent" />
              {card.tag}
            </div>
          </div>
        );
      })}
    </div>
  );
}
