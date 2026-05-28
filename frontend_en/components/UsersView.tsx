"use client";

import { useMemo, useState } from "react";
import { ColumnDef } from "@tanstack/react-table";

import { DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatNumber } from "@/lib/format";
import { UserListItem } from "@/lib/types";

type UsersViewProps = {
  users: UserListItem[];
};

const PAGE_SIZE = 20;

const columns: ColumnDef<UserListItem>[] = [
  {
    accessorKey: "displayName",
    header: "Name",
    cell: ({ row }) => (
      <div>
        <div className="font-medium">{row.original.displayName}</div>
        <div className="text-xs text-muted-foreground">{row.original.mobileOsVersion || "unknown OS version"}</div>
      </div>
    ),
  },
  {
    accessorKey: "isActive",
    header: "Status",
    cell: ({ row }) => (
      <Badge variant={row.original.isActive ? "success" : "secondary"}>
        {row.original.isActive ? "active" : "inactive"}
      </Badge>
    ),
  },
  {
    accessorKey: "patientId",
    header: "Patient ID",
    cell: ({ row }) => <span className="font-mono text-xs">{row.original.patientId}</span>,
  },
  {
    accessorKey: "mobileOs",
    header: "OS",
    cell: ({ row }) => <Badge variant="outline">{row.original.mobileOs || "unknown"}</Badge>,
  },
  {
    accessorKey: "appVersion",
    header: "App Version",
    cell: ({ row }) => row.original.appVersion || "unknown",
  },
  {
    accessorKey: "deviceCount",
    header: "Devices",
  },
  {
    accessorKey: "sessionCount",
    header: "Sessions",
  },
  {
    accessorKey: "lastSessionAt",
    header: "Last Session",
    cell: ({ row }) => formatDateTime(row.original.lastSessionAt),
  },
  {
    accessorKey: "enrollmentEndDate",
    header: "Enrollment End",
    cell: ({ row }) => row.original.enrollmentEndDate || "-",
  },
];

export function UsersView({ users }: UsersViewProps) {
  const [page, setPage] = useState(1);
  const totalUsers = users.length;
  const iosUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("ios")).length;
  const androidUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("android")).length;
  const activeUsers = users.filter((user) => user.isActive).length;
  const totalPages = Math.max(1, Math.ceil(users.length / PAGE_SIZE));

  const pagedUsers = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return users.slice(start, start + PAGE_SIZE);
  }, [page, users]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Users</h1>
        <p className="text-sm text-muted-foreground">Patient app and conversation activity.</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-4">
        {[
          ["Users", totalUsers],
          ["Active", activeUsers],
          ["iOS", iosUsers],
          ["Android", androidUsers],
        ].map(([label, value]) => (
          <Card key={String(label)}>
            <CardContent className="p-5">
              <p className="text-sm text-muted-foreground">{label}</p>
              <p className="mt-2 text-2xl font-bold">{formatNumber(Number(value))}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle>Users</CardTitle>
          <p className="text-sm text-muted-foreground">
            {Math.min((page - 1) * PAGE_SIZE + 1, totalUsers)}-{Math.min(page * PAGE_SIZE, totalUsers)} / {totalUsers}
          </p>
        </CardHeader>
        <CardContent>
          <DataTable columns={columns} data={pagedUsers} emptyMessage="No users found." />
          <div className="mt-4 flex items-center justify-end gap-2">
            <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>
              Previous
            </Button>
            <span className="text-sm text-muted-foreground">
              Page {page} of {totalPages}
            </span>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
            >
              Next
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
