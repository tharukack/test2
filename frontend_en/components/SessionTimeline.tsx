import { formatDateTime } from "@/lib/format";
import { SessionMessage } from "@/lib/types";

type SessionTimelineProps = {
  messages: SessionMessage[];
};

export function SessionTimeline({ messages }: SessionTimelineProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Message timeline</h2>
      </div>
      <div className="timeline">
        {messages.length === 0 ? (
          <p className="empty-copy">No messages for this session.</p>
        ) : (
          messages.map((message) => (
            <article key={message.messageId} className={`timeline-item ${message.role}`}>
              <div className="timeline-meta">
                <span className="badge">{message.role}</span>
                {message.syncedWithHb ? <span className="badge accent">synced</span> : null}
                <time>{formatDateTime(message.createdAt)}</time>
              </div>
              <p>{message.text}</p>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
