"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Divider,
  Grid,
  Group,
  Paper,
  Progress,
  ScrollArea,
  Select,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
} from "@mantine/core";
import { DatePickerInput } from "@mantine/dates";

import { formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { formatFilterDate, toSearchParams } from "@/lib/filters";
import { ChatsFilterOptions, DashboardFilters, SessionDetail, SessionListItem, SessionListResult } from "@/lib/types";

type ChatsViewProps = {
  filters: DashboardFilters;
  options: ChatsFilterOptions;
  result: SessionListResult;
  selectedSessionId: string;
  detail: SessionDetail | null;
};

function formatDateValue(value: Date | null) {
  if (!value) {
    return "";
  }
  return formatFilterDate(value);
}

function parseDateValue(value: string) {
  return value ? new Date(`${value}T00:00:00`) : null;
}

function formatSessionStamp(value: string) {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

function withSelection(filters: DashboardFilters, page: number, selectedSessionId: string) {
  const base = toSearchParams({ ...filters, page });
  const params = new URLSearchParams(base);
  if (selectedSessionId) {
    params.set("selectedSessionId", selectedSessionId);
  }
  return params.toString();
}

function getManualEndButtonTitle(session: SessionListItem) {
  if (session.canEndManually) {
    return "End session";
  }
  if (session.endedAt) {
    return "Session already ended";
  }
  return "Available 48 hours after session start";
}

export function ChatsView({ filters, options, result, selectedSessionId, detail }: ChatsViewProps) {
  const router = useRouter();
  const [userId, setUserId] = useState(filters.patientId);
  const [deviceId, setDeviceId] = useState(filters.deviceId);
  const [status, setStatus] = useState(filters.status);
  const [sessionId, setSessionId] = useState(filters.sessionId);
  const [from, setFrom] = useState<Date | null>(parseDateValue(filters.from));
  const [to, setTo] = useState<Date | null>(parseDateValue(filters.to));
  const [endingSessionId, setEndingSessionId] = useState<string | null>(null);
  const [endError, setEndError] = useState("");

  function apply(next: Partial<DashboardFilters> = {}) {
    const query = toSearchParams({
      ...filters,
      patientId: userId,
      deviceId,
      status,
      sessionId,
      from: formatDateValue(from) || filters.from,
      to: formatDateValue(to) || filters.to,
      page: 1,
      ...next,
    });
    router.push(`/chats?${query}`);
  }

  async function endSession(session: SessionListItem) {
    if (!session.canEndManually || endingSessionId) {
      return;
    }

    const confirmed = window.confirm(`End session ${session.sessionId.slice(0, 8)} now?`);
    if (!confirmed) {
      return;
    }

    setEndError("");
    setEndingSessionId(session.sessionId);

    try {
      const response = await fetch(`/api/conversations/${encodeURIComponent(session.sessionId)}/end`, {
        method: "POST",
      });

      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { error?: string } | null;
        throw new Error(payload?.error ?? "Could not end session");
      }

      router.refresh();
    } catch (error) {
      setEndError(error instanceof Error ? error.message : "Could not end session");
    } finally {
      setEndingSessionId(null);
    }
  }

  function renderManualEndButton(session: SessionListItem, label = "End") {
    return (
      <Button
        type="button"
        size={label === "End" ? "compact-xs" : "xs"}
        variant="light"
        color="red"
        disabled={!session.canEndManually || (endingSessionId !== null && endingSessionId !== session.sessionId)}
        loading={endingSessionId === session.sessionId}
        title={getManualEndButtonTitle(session)}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          void endSession(session);
        }}
      >
        {label}
      </Button>
    );
  }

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

          <Grid gutter="sm" align="end">
            <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
              <Select
                label="User"
                value={userId}
                onChange={(value) => {
                  setUserId(value ?? "");
                  setDeviceId("");
                }}
                data={[{ value: "", label: "All users" }, ...options.users]}
                searchable
              />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
              <Select
                label="Device"
                value={deviceId}
                onChange={(value) => setDeviceId(value ?? "")}
                disabled={!userId}
                data={[
                  { value: "", label: userId ? "All devices" : "Select user first" },
                  ...options.devices.map((device) => ({ value: device, label: device })),
                ]}
                searchable
              />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
              <Select
                label="Status"
                value={status}
                onChange={(value) => setStatus(value ?? "")}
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
                label="Session"
                value={sessionId}
                onChange={(event) => setSessionId(event.currentTarget.value)}
                placeholder="Session id"
              />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
              <DatePickerInput label="From" value={from} onChange={setFrom} clearable />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6, xl: 2 }}>
              <DatePickerInput label="To" value={to} onChange={setTo} clearable />
            </Grid.Col>
          </Grid>

          <Group mt="md">
            <Button onClick={() => apply()}>Apply filters</Button>
            <Button component={Link} href="/chats" variant="light" color="gray">
              Reset
            </Button>
          </Group>
        </Stack>
      </Card>

      {endError ? (
        <Alert color="red" variant="light" withCloseButton onClose={() => setEndError("")}>
          {endError}
        </Alert>
      ) : null}

      <Grid gutter="md">
        <Grid.Col span={{ base: 12, xl: 1.75 }}>
          <Card p="xs" h="calc(100vh - 260px)">
            <Stack gap="xs" h="100%">
              <Group justify="space-between">
                <Title order={6}>Sessions</Title>
                <Text size="xs" c="dimmed">
                  {result.total}
                </Text>
              </Group>

              <ScrollArea.Autosize mah="100%" offsetScrollbars>
                <Stack gap={6}>
                  {result.items.map((item) => {
                    const active = selectedSessionId === item.sessionId;
                    const href = `/chats?${withSelection(filters, result.page, item.sessionId)}`;

                    return (
                      <Paper
                        key={item.sessionId}
                        p={8}
                        radius="md"
                        withBorder
                        style={{
                          background: active
                            ? "linear-gradient(135deg, rgba(44,141,255,0.12), rgba(0,193,138,0.08))"
                            : "rgba(255,255,255,0.82)",
                          borderColor: active ? "rgba(44,141,255,0.35)" : undefined,
                        }}
                      >
                        <Stack gap={4}>
                          <Group justify="space-between" wrap="nowrap" gap={4} align="flex-start">
                            <Text
                              component={Link}
                              href={href}
                              size="xs"
                              c="dimmed"
                              style={{ lineHeight: 1.3, minWidth: 0 }}
                            >
                              {formatSessionStamp(item.startedAt)}
                            </Text>
                            <Badge
                              size="xs"
                              variant="light"
                              color={item.status === "active" ? "green" : "gray"}
                              style={{ flexShrink: 0 }}
                            >
                              {item.status}
                            </Badge>
                          </Group>
                          <Group justify="space-between" wrap="nowrap" gap={4}>
                            <Text
                              component={Link}
                              href={href}
                              size="xs"
                              c="dimmed"
                              ff="var(--font-mono), monospace"
                              style={{ lineHeight: 1.25, minWidth: 0 }}
                            >
                              {item.sessionId.slice(0, 8)}
                            </Text>
                            {renderManualEndButton(item)}
                          </Group>
                        </Stack>
                      </Paper>
                    );
                  })}
                  {result.items.length === 0 ? <Text c="dimmed">No chats match the current filters.</Text> : null}
                </Stack>
              </ScrollArea.Autosize>

              <Group justify="space-between" gap={4}>
                <Button
                  component={Link}
                  href={result.page <= 1 ? "#" : `/chats?${withSelection(filters, result.page - 1, selectedSessionId)}`}
                  variant="light"
                  color="gray"
                  disabled={result.page <= 1}
                  size="compact-xs"
                >
                  Prev
                </Button>
                <Text size="xs" c="dimmed">
                  {result.page}/{result.totalPages}
                </Text>
                <Button
                  component={Link}
                  href={
                    result.page >= result.totalPages ? "#" : `/chats?${withSelection(filters, result.page + 1, selectedSessionId)}`
                  }
                  variant="light"
                  color="gray"
                  disabled={result.page >= result.totalPages}
                  size="compact-xs"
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
                      {detail.session.userDisplayName}
                      {detail.session.deviceId ? ` • Device ${detail.session.deviceId}` : ""}
                    </Text>
                  </Stack>
                  <Group gap="xs" justify="flex-end">
                    <Badge variant="light" color={detail.session.status === "active" ? "green" : "gray"}>
                      {detail.session.status}
                    </Badge>
                    {renderManualEndButton(detail.session, "End session")}
                  </Group>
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

        <Grid.Col span={{ base: 12, xl: 4 }}>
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
