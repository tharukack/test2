"use client";

import Link from "next/link";
import {
  Badge,
  Button,
  Card,
  Divider,
  Grid,
  Group,
  NativeSelect,
  Paper,
  Progress,
  ScrollArea,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
} from "@mantine/core";

import { formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { toSearchParams } from "@/lib/filters";
import { ChatsFilterOptions, DashboardFilters, SessionDetail, SessionListResult } from "@/lib/types";

type ChatsViewProps = {
  filters: DashboardFilters;
  options: ChatsFilterOptions;
  result: SessionListResult;
  selectedSessionId: string;
  detail: SessionDetail | null;
};

function withSelection(filters: DashboardFilters, page: number, selectedSessionId: string) {
  const base = toSearchParams({ ...filters, page });
  const params = new URLSearchParams(base);
  if (selectedSessionId) {
    params.set("selectedSessionId", selectedSessionId);
  }
  return params.toString();
}

export function ChatsView({ filters, options, result, selectedSessionId, detail }: ChatsViewProps) {
  return (
    <Stack gap="md">
      <Card
        p="lg"
        radius="28px"
        style={{
          background: "rgba(255,255,255,0.78)",
          backdropFilter: "blur(18px)",
        }}
      >
        <Stack gap="sm">
          <Group justify="space-between">
            <Title order={3}>Chats</Title>
            <ThemeIcon
              size={44}
              radius="xl"
              style={{ background: "linear-gradient(135deg, #2c8dff 0%, #00c18a 100%)", color: "#fff" }}
            >
              <Text fw={800}>C</Text>
            </ThemeIcon>
          </Group>

          <form method="get">
            <Grid gutter="sm" align="end">
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <NativeSelect
                  label="User ID"
                  name="userId"
                  defaultValue={filters.patientId}
                  onChange={(event) => event.currentTarget.form?.requestSubmit()}
                  data={[{ value: "", label: "All users" }, ...options.users.map((user) => ({ value: user, label: user }))]}
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <NativeSelect
                  key={filters.patientId || "no-user"}
                  label="Device"
                  name="deviceId"
                  defaultValue={filters.deviceId}
                  disabled={!filters.patientId}
                  data={[
                    { value: "", label: filters.patientId ? "All devices" : "Select user first" },
                    ...options.devices.map((device) => ({ value: device, label: device })),
                  ]}
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <NativeSelect
                  label="Status"
                  name="status"
                  defaultValue={filters.status}
                  data={[
                    { value: "", label: "All" },
                    { value: "active", label: "Active" },
                    { value: "ended", label: "Ended" },
                    { value: "completed", label: "Completed" },
                    { value: "started", label: "Started" },
                  ]}
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <TextInput
                  name="sessionId"
                  label="Session Search"
                  defaultValue={filters.sessionId}
                  placeholder="Search by session id"
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <TextInput type="date" name="from" label="From" defaultValue={filters.from} />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
                <TextInput type="date" name="to" label="To" defaultValue={filters.to} />
              </Grid.Col>
            </Grid>

            <input type="hidden" name="page" value="1" />
            <input type="hidden" name="pageSize" value={String(filters.pageSize)} />

            <Group mt="md">
              <Button type="submit">Apply filters</Button>
              <Button component={Link} href="/chats" variant="light" color="gray">
                Reset
              </Button>
            </Group>
          </form>
        </Stack>
      </Card>

      <Grid gutter="md">
        <Grid.Col span={{ base: 12, xl: 3 }}>
          <Card p="md" h="calc(100vh - 260px)">
            <Stack gap="sm" h="100%">
              <Group justify="space-between">
                <Title order={5}>Sessions</Title>
                <Text size="sm" c="dimmed">
                  {result.total}
                </Text>
              </Group>

              <ScrollArea.Autosize mah="100%" offsetScrollbars>
                <Stack gap="xs">
                  {result.items.map((item) => {
                    const active = selectedSessionId === item.sessionId;
                    const href = `/chats?${withSelection(filters, result.page, item.sessionId)}`;

                    return (
                      <Paper
                        key={item.sessionId}
                        component={Link}
                        href={href}
                        p="md"
                        radius="xl"
                        withBorder
                        style={{
                          background: active
                            ? "linear-gradient(135deg, rgba(44,141,255,0.12), rgba(0,193,138,0.08))"
                            : "rgba(255,255,255,0.82)",
                          borderColor: active ? "rgba(44,141,255,0.35)" : undefined,
                        }}
                      >
                        <Stack gap={6}>
                          <Group justify="space-between" wrap="nowrap">
                            <Text size="xs" c="dimmed">
                              {formatDateTime(item.startedAt)}
                            </Text>
                            <Badge variant="light" color={item.status === "active" ? "green" : "gray"}>
                              {item.status}
                            </Badge>
                          </Group>
                          <Text size="xs" c="dimmed" ff="var(--font-mono), monospace">
                            {item.sessionId.slice(0, 12)}
                          </Text>
                        </Stack>
                      </Paper>
                    );
                  })}
                  {result.items.length === 0 ? <Text c="dimmed">No chats match the current filters.</Text> : null}
                </Stack>
              </ScrollArea.Autosize>

              <Group justify="space-between">
                <Button
                  component={Link}
                  href={result.page <= 1 ? "#" : `/chats?${withSelection(filters, result.page - 1, selectedSessionId)}`}
                  variant="light"
                  color="gray"
                  disabled={result.page <= 1}
                >
                  Previous
                </Button>
                <Text size="sm" c="dimmed">
                  {result.page} / {result.totalPages}
                </Text>
                <Button
                  component={Link}
                  href={
                    result.page >= result.totalPages ? "#" : `/chats?${withSelection(filters, result.page + 1, selectedSessionId)}`
                  }
                  variant="light"
                  color="gray"
                  disabled={result.page >= result.totalPages}
                >
                  Next
                </Button>
              </Group>
            </Stack>
          </Card>
        </Grid.Col>

        <Grid.Col span={{ base: 12, xl: 6 }}>
          <Card p="md" h="calc(100vh - 260px)">
            {!detail ? (
              <Stack justify="center" align="center" h="100%">
                <Text c="dimmed">Select a session to inspect the full transcript.</Text>
              </Stack>
            ) : (
              <Stack gap="md" h="100%">
                <Group justify="space-between" align="flex-start">
                  <Stack gap={2}>
                    <Title order={4}>Transcript</Title>
                    <Text size="sm" c="dimmed">
                      User {detail.session.patientId}
                      {detail.session.deviceId ? ` • Device ${detail.session.deviceId}` : ""}
                    </Text>
                  </Stack>
                  <Badge variant="light" color={detail.session.status === "active" ? "green" : "gray"}>
                    {detail.session.status}
                  </Badge>
                </Group>

                <ScrollArea.Autosize mah="100%" offsetScrollbars>
                  <Stack gap="sm">
                    {detail.messages.length === 0 ? (
                      <Text c="dimmed">No messages available for this session.</Text>
                    ) : (
                      detail.messages.map((message) => (
                        <Paper
                          key={message.messageId}
                          p="md"
                          radius="24px"
                          withBorder
                          ml={message.role === "assistant" ? 0 : "12%"}
                          mr={message.role === "assistant" ? "12%" : 0}
                          style={{
                            background:
                              message.role === "assistant"
                                ? "linear-gradient(180deg, rgba(241,246,255,0.96), rgba(233,244,255,0.94))"
                                : "linear-gradient(180deg, rgba(235,255,248,0.98), rgba(228,252,244,0.94))",
                          }}
                        >
                          <Group justify="space-between" mb={8}>
                            <Badge variant="dot" color={message.role === "assistant" ? "blue" : "teal"}>
                              {message.role}
                            </Badge>
                            <Text size="xs" c="dimmed">
                              {formatDateTime(message.createdAt)}
                            </Text>
                          </Group>
                          <Text style={{ whiteSpace: "pre-wrap", lineHeight: 1.6 }}>{message.text}</Text>
                        </Paper>
                      ))
                    )}
                  </Stack>
                </ScrollArea.Autosize>
              </Stack>
            )}
          </Card>
        </Grid.Col>

        <Grid.Col span={{ base: 12, xl: 3 }}>
          <Card p="md" h="calc(100vh - 260px)">
            {!detail ? (
              <Stack justify="center" align="center" h="100%">
                <Text c="dimmed">Session insights will appear here.</Text>
              </Stack>
            ) : (
              <ScrollArea.Autosize mah="100%" offsetScrollbars>
                <Stack gap="md">
                  <Title order={5}>Details</Title>

                  <Paper p="md" radius="xl" bg="gray.0">
                    <Group justify="space-between">
                      <Text size="sm" c="dimmed">
                        Turns
                      </Text>
                      <Text fw={700}>{detail.session.turnCount}</Text>
                    </Group>
                    <Group justify="space-between" mt={8}>
                      <Text size="sm" c="dimmed">
                        Messages
                      </Text>
                      <Text fw={700}>{detail.session.messageCount}</Text>
                    </Group>
                    <Group justify="space-between" mt={8}>
                      <Text size="sm" c="dimmed">
                        Duration
                      </Text>
                      <Text fw={700}>{formatDuration(detail.session.durationSeconds)}</Text>
                    </Group>
                  </Paper>

                  <div>
                    <Group justify="space-between" mb={6}>
                      <Text size="sm" fw={600}>
                        KB hit rate
                      </Text>
                      <Text size="sm" c="dimmed">
                        {formatPercent(detail.insights.kbHitRate)}
                      </Text>
                    </Group>
                    <Progress value={detail.insights.kbHitRate} size="lg" radius="xl" color="blue" />
                  </div>

                  <div>
                    <Group justify="space-between" mb={6}>
                      <Text size="sm" fw={600}>
                        Web search rate
                      </Text>
                      <Text size="sm" c="dimmed">
                        {formatPercent(detail.insights.webSearchRate)}
                      </Text>
                    </Group>
                    <Progress value={detail.insights.webSearchRate} size="lg" radius="xl" color="teal" />
                  </div>

                  <div>
                    <Group justify="space-between" mb={6}>
                      <Text size="sm" fw={600}>
                        Small talk rate
                      </Text>
                      <Text size="sm" c="dimmed">
                        {formatPercent(detail.insights.smallTalkRate)}
                      </Text>
                    </Group>
                    <Progress value={detail.insights.smallTalkRate} size="lg" radius="xl" color="grape" />
                  </div>

                  <Divider />

                  <div>
                    <Title order={6}>Top intents</Title>
                    <Stack gap="xs" mt="sm">
                      {detail.insights.intentCounts.slice(0, 4).map((item) => (
                        <Paper key={item.label} p="sm" radius="lg" bg="rgba(246,248,251,0.9)">
                          <Group justify="space-between">
                            <Text size="sm">{item.label}</Text>
                            <Text size="sm" c="dimmed">
                              {item.value}
                            </Text>
                          </Group>
                        </Paper>
                      ))}
                      {detail.insights.intentCounts.length === 0 ? <Text c="dimmed" size="sm">No intent labels.</Text> : null}
                    </Stack>
                  </div>

                  <div>
                    <Title order={6}>Top categories</Title>
                    <Stack gap="xs" mt="sm">
                      {detail.insights.categoryCounts.slice(0, 4).map((item) => (
                        <Paper key={item.label} p="sm" radius="lg" bg="rgba(246,248,251,0.9)">
                          <Group justify="space-between">
                            <Text size="sm">{item.label}</Text>
                            <Text size="sm" c="dimmed">
                              {item.value}
                            </Text>
                          </Group>
                        </Paper>
                      ))}
                      {detail.insights.categoryCounts.length === 0 ? <Text c="dimmed" size="sm">No categories.</Text> : null}
                    </Stack>
                  </div>
                </Stack>
              </ScrollArea.Autosize>
            )}
          </Card>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}
