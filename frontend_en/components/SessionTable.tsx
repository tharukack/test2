import Link from "next/link";

import { formatDateTime, formatDuration, formatNumber } from "@/lib/format";
import { DashboardFilters, SessionListResult } from "@/lib/types";
import { toSearchParams } from "@/lib/filters";

type SessionTableProps = {
  result: SessionListResult;
  filters: DashboardFilters;
};

export function SessionTable({ result, filters }: SessionTableProps) {
  const pageParams = (page: number) =>
    toSearchParams({
      ...filters,
      page,
    });

  return (
    <section className="panel">
      <div className="panel-header split">
        <div>
          <h2>Conversation sessions</h2>
          <p>{formatNumber(result.total)} matching sessions</p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Patient</th>
              <th>Session</th>
              <th>Status</th>
              <th>Started</th>
              <th>Ended</th>
              <th>Duration</th>
              <th>Turns</th>
              <th>Messages</th>
              <th>Flags</th>
            </tr>
          </thead>
          <tbody>
            {result.items.map((item) => (
              <tr key={item.sessionId}>
                <td>{item.patientId}</td>
                <td>
                  <Link href={`/conversations/${item.sessionId}`} className="inline-link">
                    {item.sessionId.slice(0, 8)}...
                  </Link>
                </td>
                <td>
                  <span className={`badge ${item.status === "active" ? "accent" : ""}`}>{item.status}</span>
                </td>
                <td>{formatDateTime(item.startedAt)}</td>
                <td>{formatDateTime(item.endedAt)}</td>
                <td>{formatDuration(item.durationSeconds)}</td>
                <td>{item.turnCount}</td>
                <td>{item.messageCount}</td>
                <td>
                  <div className="flag-stack">
                    <span className="badge">small talk {item.smallTalkTurns}</span>
                    <span className="badge">web {item.webSearchTurns}</span>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pagination">
        <a
          className={`ghost-button ${result.page <= 1 ? "disabled" : ""}`}
          href={result.page <= 1 ? "#" : `?${pageParams(result.page - 1)}`}
        >
          Previous
        </a>
        <span>
          Page {result.page} of {result.totalPages}
        </span>
        <a
          className={`ghost-button ${result.page >= result.totalPages ? "disabled" : ""}`}
          href={result.page >= result.totalPages ? "#" : `?${pageParams(result.page + 1)}`}
        >
          Next
        </a>
      </div>
    </section>
  );
}
