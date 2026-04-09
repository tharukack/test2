"use client";

import { useMemo, useState } from "react";
import { Badge, Card, Group, Pagination, Paper, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";

import { formatDateTime, formatNumber } from "@/lib/format";
import { UserListItem } from "@/lib/types";

type UsersViewProps = {
  users: UserListItem[];
};

const PAGE_SIZE = 20;

export function UsersView({ users }: UsersViewProps) {
  const [page, setPage] = useState(1);
  const totalUsers = users.length;
  const iosUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("ios")).length;
  const androidUsers = users.filter((user) => user.mobileOs?.toLowerCase().includes("android")).length;
  const activeUsers = users.filter((user) => user.isActive).length;

  const pagedUsers = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return users.slice(start, start + PAGE_SIZE);
  }, [page, users]);

  const totalPages = Math.max(1, Math.ceil(users.length / PAGE_SIZE));

  return (
    <Stack gap="md">
      <SimpleGrid cols={{ base: 1, sm: 4 }} spacing="md">
        <Paper p="lg">
          <Text size="sm" c="dimmed">
            Users
          </Text>
          <Title order={2}>{formatNumber(totalUsers)}</Title>
        </Paper>
        <Paper p="lg">
          <Text size="sm" c="dimmed">
            Active
          </Text>
          <Title order={2}>{formatNumber(activeUsers)}</Title>
        </Paper>
        <Paper p="lg">
          <Text size="sm" c="dimmed">
            iOS
          </Text>
          <Title order={2}>{formatNumber(iosUsers)}</Title>
        </Paper>
        <Paper p="lg">
          <Text size="sm" c="dimmed">
            Android
          </Text>
          <Title order={2}>{formatNumber(androidUsers)}</Title>
        </Paper>
      </SimpleGrid>

      <Card p="lg">
        <Stack gap="md">
          <Group justify="space-between" align="center">
            <Title order={4}>Users</Title>
            <Text size="sm" c="dimmed">
              {Math.min((page - 1) * PAGE_SIZE + 1, totalUsers)}-{Math.min(page * PAGE_SIZE, totalUsers)} / {totalUsers}
            </Text>
          </Group>
          <Table.ScrollContainer minWidth={980}>
            <Table verticalSpacing="sm" highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Name</Table.Th>
                  <Table.Th>Status</Table.Th>
                  <Table.Th>Patient ID</Table.Th>
                  <Table.Th>OS</Table.Th>
                  <Table.Th>App Version</Table.Th>
                  <Table.Th>Devices</Table.Th>
                  <Table.Th>Sessions</Table.Th>
                  <Table.Th>Last Session</Table.Th>
                  <Table.Th>Enrollment End</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {pagedUsers.map((user) => (
                  <Table.Tr key={user.patientId}>
                    <Table.Td>
                      <Stack gap={2}>
                        <Text fw={600}>{user.displayName}</Text>
                        {user.mobileOsVersion ? (
                          <Text size="xs" c="dimmed">
                            {user.mobileOsVersion}
                          </Text>
                        ) : null}
                      </Stack>
                    </Table.Td>
                    <Table.Td>
                      <Badge variant="light" color={user.isActive ? "green" : "gray"}>
                        {user.isActive ? "active" : "inactive"}
                      </Badge>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" ff="var(--font-mono), monospace">
                        {user.patientId}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Badge variant="light" color="gray">
                        {user.mobileOs || "unknown"}
                      </Badge>
                    </Table.Td>
                    <Table.Td>{user.appVersion || "unknown"}</Table.Td>
                    <Table.Td>{user.deviceCount}</Table.Td>
                    <Table.Td>{user.sessionCount}</Table.Td>
                    <Table.Td>{formatDateTime(user.lastSessionAt)}</Table.Td>
                    <Table.Td>{user.enrollmentEndDate || "-"}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
          <Group justify="flex-end">
            <Pagination value={page} onChange={setPage} total={totalPages} />
          </Group>
        </Stack>
      </Card>
    </Stack>
  );
}
