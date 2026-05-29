"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ColumnDef } from "@tanstack/react-table";
import { Search } from "lucide-react";

import { DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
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
        <Link
          href={`/chats?userId=${encodeURIComponent(row.original.patientId)}`}
          className="font-medium text-primary hover:underline"
        >
          {row.original.displayName}
        </Link>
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
    cell: ({ row }) => (
      <Link
        href={`/chats?userId=${encodeURIComponent(row.original.patientId)}`}
        className="font-mono text-xs text-primary hover:underline"
      >
        {row.original.patientId}
      </Link>
    ),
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
  {
    id: "actions",
    header: "",
    cell: ({ row }) => (
      <Button asChild variant="outline" size="sm">
        <Link href={`/chats?userId=${encodeURIComponent(row.original.patientId)}`}>Chats</Link>
      </Button>
    ),
  },
];

export function UsersView({ users }: UsersViewProps) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [os, setOs] = useState("");
  const [appVersion, setAppVersion] = useState("");
  const totalUsers = users.length;
  const iosUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("ios")).length;
  const androidUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("android")).length;
  const activeUsers = users.filter((user) => user.isActive).length;

  const osOptions = useMemo(() => {
    return Array.from(new Set(users.map((user) => user.mobileOs || "unknown"))).sort((a, b) => a.localeCompare(b));
  }, [users]);

  const appVersionOptions = useMemo(() => {
    return Array.from(new Set(users.map((user) => user.appVersion || "unknown"))).sort((a, b) => a.localeCompare(b));
  }, [users]);

  const filteredUsers = useMemo(() => {
    const searchText = search.trim().toLowerCase();
    return users.filter((user) => {
      if (status === "active" && !user.isActive) {
        return false;
      }
      if (status === "inactive" && user.isActive) {
        return false;
      }
      if (os && (user.mobileOs || "unknown") !== os) {
        return false;
      }
      if (appVersion && (user.appVersion || "unknown") !== appVersion) {
        return false;
      }
      if (!searchText) {
        return true;
      }

      const searchable = [
        user.displayName,
        user.patientId,
        user.firstName,
        user.lastName,
        user.mobileOs,
        user.mobileOsVersion,
        user.appVersion,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();

      return searchable.includes(searchText);
    });
  }, [appVersion, os, search, status, users]);

  const totalPages = Math.max(1, Math.ceil(filteredUsers.length / PAGE_SIZE));

  useEffect(() => {
    setPage(1);
  }, [appVersion, os, search, status]);

  const pagedUsers = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return filteredUsers.slice(start, start + PAGE_SIZE);
  }, [filteredUsers, page]);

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
        <CardHeader>
          <CardTitle>User filters</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <div className="space-y-2">
              <Label htmlFor="user-search">Search users</Label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="user-search"
                  value={search}
                  onChange={(event) => setSearch(event.currentTarget.value)}
                  placeholder="Name, patient ID, app version"
                  className="pl-9"
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="user-status">Status</Label>
              <Select id="user-status" value={status} onChange={(event) => setStatus(event.currentTarget.value)}>
                <option value="">All statuses</option>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="user-os">OS</Label>
              <Select id="user-os" value={os} onChange={(event) => setOs(event.currentTarget.value)}>
                <option value="">All operating systems</option>
                {osOptions.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="user-app-version">App version</Label>
              <Select id="user-app-version" value={appVersion} onChange={(event) => setAppVersion(event.currentTarget.value)}>
                <option value="">All app versions</option>
                {appVersionOptions.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
            </div>
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-muted-foreground">
              Showing {formatNumber(filteredUsers.length)} of {formatNumber(totalUsers)} users.
            </p>
            <Button
              variant="outline"
              disabled={!search && !status && !os && !appVersion}
              onClick={() => {
                setSearch("");
                setStatus("");
                setOs("");
                setAppVersion("");
              }}
            >
              Reset filters
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle>Users</CardTitle>
          <p className="text-sm text-muted-foreground">
            {filteredUsers.length === 0 ? 0 : Math.min((page - 1) * PAGE_SIZE + 1, filteredUsers.length)}-
            {Math.min(page * PAGE_SIZE, filteredUsers.length)} / {filteredUsers.length}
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
