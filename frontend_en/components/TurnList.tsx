import { formatDateTime, formatDuration } from "@/lib/format";
import { SessionTurn } from "@/lib/types";

type TurnListProps = {
  turns: SessionTurn[];
};

export function TurnList({ turns }: TurnListProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Turn processing</h2>
      </div>
      <div className="turn-list">
        {turns.length === 0 ? (
          <p className="empty-copy">No turns for this session.</p>
        ) : (
          turns.map((turn) => (
            <article key={turn.turnId} className="turn-card">
              <div className="turn-header">
                <div className="flag-stack">
                  <span className="badge">{turn.status}</span>
                  {turn.isSmallTalk ? <span className="badge">small talk</span> : null}
                  {turn.needsWebSearch ? <span className="badge accent">web search</span> : null}
                </div>
                <time>{formatDateTime(turn.createdAt)}</time>
              </div>
              <div className="turn-grid">
                <div>
                  <h3>Raw query</h3>
                  <p>{turn.rawQuery}</p>
                </div>
                <div>
                  <h3>Normalized queries</h3>
                  <p>{turn.normalizedQueries?.join(", ") || "—"}</p>
                </div>
                <div>
                  <h3>Classification</h3>
                  <p>
                    {turn.classification?.map((item) => `${item.intent} / ${item.category} / ${item.subcategory}`).join(" | ") || "—"}
                  </p>
                </div>
                <div>
                  <h3>Final response</h3>
                  <p>{turn.finalResponseText || turn.smallTalkResponse || turn.calmingResponse || "—"}</p>
                </div>
                <div>
                  <h3>KB item IDs</h3>
                  <p>{turn.kbItemIds?.join(", ") || "—"}</p>
                </div>
                <div>
                  <h3>Duration</h3>
                  <p>{formatDuration(turn.durationSeconds)}</p>
                </div>
              </div>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
