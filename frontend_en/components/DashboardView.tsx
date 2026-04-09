"use client";

import { BarChart, DonutChart, LineChart } from "@mantine/charts";
import { Card, Grid, Group, Paper, Progress, SimpleGrid, Stack, Text, ThemeIcon, Title } from "@mantine/core";

import { formatDuration, formatNumber, formatPercent } from "@/lib/format";
import { DashboardOverview } from "@/lib/types";

type DashboardViewProps = {
  overview: DashboardOverview;
};

function MetricCard({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent: string;
}) {
  return (
    <Paper
      p="lg"
      radius="xl"
      withBorder
      style={{
        background: "rgba(255,255,255,0.78)",
        backdropFilter: "blur(16px)",
      }}
    >
      <Group justify="space-between" align="flex-start">
        <Stack gap={6}>
          <Text size="sm" c="dimmed">
            {label}
          </Text>
          <Title order={2}>{value}</Title>
        </Stack>
        <ThemeIcon
          radius="xl"
          size={44}
          style={{
            background: accent,
            color: "#fff",
            boxShadow: "0 14px 24px rgba(21, 32, 51, 0.12)",
          }}
        >
          <Text fw={800}>•</Text>
        </ThemeIcon>
      </Group>
    </Paper>
  );
}

function mergeTrendData(overview: DashboardOverview) {
  const lookup = new Map<string, { day: string; chats: number; turns: number; messages: number }>();

  for (const item of overview.trends.chats) {
    lookup.set(item.day, { day: item.day, chats: item.value, turns: 0, messages: 0 });
  }

  for (const item of overview.trends.turns) {
    const existing = lookup.get(item.day) ?? { day: item.day, chats: 0, turns: 0, messages: 0 };
    existing.turns = item.value;
    lookup.set(item.day, existing);
  }

  for (const item of overview.trends.messages) {
    const existing = lookup.get(item.day) ?? { day: item.day, chats: 0, turns: 0, messages: 0 };
    existing.messages = item.value;
    lookup.set(item.day, existing);
  }

  return Array.from(lookup.values()).sort((a, b) => a.day.localeCompare(b.day));
}

export function DashboardView({ overview }: DashboardViewProps) {
  const trendData = mergeTrendData(overview);
  const statusData = overview.distributions.status.map((item, index) => ({
    name: item.label,
    value: item.value,
    color: ["brand.6", "mint.7", "ink.6", "yellow.6", "grape.6"][index % 5],
  }));
  const deviceData = overview.distributions.topDevices.map((item) => ({
    name: item.label,
    sessions: item.value,
  }));

  return (
    <Stack gap="md">
      <SimpleGrid cols={{ base: 1, sm: 2, xl: 5 }} spacing="md">
        <MetricCard label="Active Users" value={formatNumber(overview.kpis.activeUsers)} accent="#1777e3" />
        <MetricCard label="Active Sessions" value={formatNumber(overview.kpis.activeSessions)} accent="#00a777" />
        <MetricCard label="Total Chats" value={formatNumber(overview.kpis.totalChats)} accent="#40536c" />
        <MetricCard label="Web Search Rate" value={formatPercent(overview.kpis.webSearchRate)} accent="#6d7e9f" />
        <MetricCard label="Total Messages" value={formatNumber(overview.kpis.totalMessages)} accent="#0c6acb" />
      </SimpleGrid>

      <Grid gutter="md">
        <Grid.Col span={{ base: 12, xl: 8 }}>
          <Card p="lg">
            <Stack gap="sm">
              <Group justify="space-between">
                <Title order={4}>Traffic</Title>
              </Group>
              <LineChart
                h={320}
                data={trendData}
                dataKey="day"
                curveType="natural"
                withLegend
                gridAxis="xy"
                series={[
                  { name: "chats", color: "brand.6", label: "Chats" },
                  { name: "turns", color: "mint.7", label: "Turns" },
                  { name: "messages", color: "ink.7", label: "Messages" },
                ]}
                yAxisProps={{ width: 52 }}
                tickLine="y"
              />
            </Stack>
          </Card>
        </Grid.Col>

        <Grid.Col span={{ base: 12, xl: 4 }}>
          <Card p="lg" h="100%">
            <Stack gap="sm">
              <Title order={4}>Status</Title>
              <DonutChart
                data={statusData}
                h={240}
                chartLabel={formatNumber(overview.kpis.totalChats)}
                withLabelsLine
                tooltipDataSource="segment"
              />
            </Stack>
          </Card>
        </Grid.Col>

        <Grid.Col span={{ base: 12, xl: 7 }}>
          <Card p="lg">
            <Stack gap="sm">
              <Title order={4}>Devices</Title>
              <BarChart
                h={280}
                data={deviceData}
                dataKey="name"
                orientation="vertical"
                series={[{ name: "sessions", color: "brand.6", label: "Sessions" }]}
              />
            </Stack>
          </Card>
        </Grid.Col>

        <Grid.Col span={{ base: 12, xl: 5 }}>
          <Card p="lg">
            <Stack gap="md">
              <Title order={4}>Users</Title>
              <Stack gap="sm">
                {overview.distributions.topUsers.map((item) => {
                  const pct = overview.kpis.totalChats > 0 ? (item.value / overview.kpis.totalChats) * 100 : 0;
                  return (
                    <div key={item.label}>
                      <Group justify="space-between" mb={6}>
                        <Text size="sm" fw={600}>
                          {item.label}
                        </Text>
                        <Text size="sm" c="dimmed">
                          {item.value}
                        </Text>
                      </Group>
                      <Progress value={pct} size="lg" radius="xl" color="brand" />
                    </div>
                  );
                })}
              </Stack>
            </Stack>
          </Card>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}
