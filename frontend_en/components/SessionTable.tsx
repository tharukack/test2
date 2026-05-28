"use client";

import Link from "next/link";
import { ColumnDef } from "@tanstack/react-table";

import { DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatDuration, formatNumber } from "@/lib/format";
import { toSearchParams } from "@/lib/filters";
import { DashboardFilters, SessionListItem, SessionListResult } from "@/lib/types";

type SessionTableProps = {
  result: SessionListResult;
  filters: DashboardFilters;
};

const columns: ColumnDef<SessionListItem>[] = [
  {
    accessorKey: "patientId",
    header: "Patient",
    cell: ({ row }) => <span className="font-mono text-xs">{row.original.patientId}</span>,
  },
  {
    accessorKey: "sessionId",
    header: "Session",
    cell: ({ row }) => (
      <Link href={`/chats?selectedSessionId=${row.original.sessionId}`} className="font-mono text-xs text-primary hover:underline">
        {row.original.sessionId.slice(0, 8)}
      </Link>
    ),
  },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => <Badge variant={row.original.status === "active" ? "success" : "secondary"}>{row.original.status}</Badge>,
  },
  {
    accessorKey: "startedAt",
    header: "Started",
    cell: ({ row }) => formatDateTime(row.original.startedAt),
  },
  {
    accessorKey: "endedAt",
    header: "Ended",
    cell: ({ row }) => formatDateTime(row.original.endedAt),
  },
  {
    accessorKey: "durationSeconds",
    header: "Duration",
    cell: ({ row }) => formatDuration(row.original.durationSeconds),
  },
  {
    accessorKey: "turnCount",
    header: "Turns",
  },
  {
    accessorKey: "messageCount",
    header: "Messages",
  },
  {
    id: "flags",
    header: "Flags",
    cell: ({ row }) => (
      <div className="flex flex-wrap gap-1">
        <Badge variant="outline">small {row.original.smallTalkTurns}</Badge>
        <Badge variant="outline">web {row.original.webSearchTurns}</Badge>
        <Badge variant="outline">cache {row.original.semanticCacheTurns + row.original.smallTalkCacheTurns}</Badge>
      </div>
    ),
  },
];

export function SessionTable({ result, filters }: SessionTableProps) {
  const pageParams = (page: number) =>
    toSearchParams({
      ...filters,
      page,
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Conversation sessions</CardTitle>
        <p className="text-sm text-muted-foreground">{formatNumber(result.total)} matching sessions</p>
      </CardHeader>
      <CardContent>
        <DataTable columns={columns} data={result.items} emptyMessage="No sessions match the current filters." />
        <div className="mt-4 flex items-center justify-between">
          <Button asChild variant="outline" size="sm" aria-disabled={result.page <= 1}>
            <a href={result.page <= 1 ? "#" : `?${pageParams(result.page - 1)}`}>Previous</a>
          </Button>
          <span className="text-sm text-muted-foreground">
            Page {result.page} of {result.totalPages}
          </span>
          <Button asChild variant="outline" size="sm" aria-disabled={result.page >= result.totalPages}>
            <a href={result.page >= result.totalPages ? "#" : `?${pageParams(result.page + 1)}`}>Next</a>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
