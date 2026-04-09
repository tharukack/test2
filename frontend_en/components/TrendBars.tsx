type TrendPoint = {
  day: string;
  value: number;
};

type TrendBarsProps = {
  title: string;
  data: TrendPoint[];
};

export function TrendBars({ title, data }: TrendBarsProps) {
  const max = Math.max(...data.map((item) => item.value), 1);

  return (
    <section className="panel chart-panel">
      <div className="panel-header">
        <h2>{title}</h2>
      </div>
      <div className="trend-bars">
        {data.length === 0 ? (
          <p className="empty-copy">No data for the selected range.</p>
        ) : (
          data.map((item) => (
            <div key={item.day} className="trend-bar-item">
              <div className="trend-bar-track">
                <div className="trend-bar-fill" style={{ height: `${(item.value / max) * 100}%` }} />
              </div>
              <span>{item.day.slice(5)}</span>
              <strong>{item.value}</strong>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
