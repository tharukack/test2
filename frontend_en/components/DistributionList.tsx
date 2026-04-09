type DistributionItem = {
  label: string;
  value: number;
};

type DistributionListProps = {
  title: string;
  items: DistributionItem[];
};

export function DistributionList({ title, items }: DistributionListProps) {
  const max = Math.max(...items.map((item) => item.value), 1);

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{title}</h2>
      </div>
      <div className="distribution-list">
        {items.length === 0 ? (
          <p className="empty-copy">No matching records.</p>
        ) : (
          items.map((item) => (
            <div key={item.label} className="distribution-row">
              <div className="distribution-copy">
                <span>{item.label}</span>
                <strong>{item.value}</strong>
              </div>
              <div className="distribution-track">
                <div className="distribution-fill" style={{ width: `${(item.value / max) * 100}%` }} />
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
