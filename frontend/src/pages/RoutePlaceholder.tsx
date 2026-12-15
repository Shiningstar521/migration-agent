interface RoutePlaceholderProps {
  index: string;
  title: string;
  description: string;
}

export function RoutePlaceholder({ index, title, description }: RoutePlaceholderProps) {
  return (
    <section className="page page-enter">
      <header className="page-header">
        <div>
          <p className="page-kicker">
            <span className="page-kicker__index">{index}</span>
            Workbench
          </p>
          <h1 className="page-title">{title}</h1>
          <p className="page-lead">{description}</p>
        </div>
      </header>
    </section>
  );
}
