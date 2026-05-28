"use client";

import {
  Activity,
  DatabaseZap,
  MessageSquare,
  Search,
  Users,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { formatDuration, formatNumber, formatPercent } from "@/lib/format";
import { DashboardOverview } from "@/lib/types";

type DashboardViewProps = {
  overview: DashboardOverview;
};

const chartColors = ["#2563eb", "#0f9f7a", "#64748b", "#d97706", "#7c3aed", "#dc2626"];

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

function MetricCard({
  label,
  value,
  icon: Icon,
}: {
  label: string;
  value: string;
  icon: typeof Users;
}) {
  return (
    <Card>
      <CardContent className="flex items-start justify-between p-5">
        <div>
          <p className="text-sm text-muted-foreground">{label}</p>
          <p className="mt-2 text-2xl font-bold">{value}</p>
        </div>
        <div className="grid h-10 w-10 place-items-center rounded-md bg-primary/10 text-primary">
          <Icon className="h-5 w-5" />
        </div>
      </CardContent>
    </Card>
  );
}

function DistributionRows({ items }: { items: Array<{ label: string; value: number }> }) {
  const max = Math.max(...items.map((item) => item.value), 1);

  if (!items.length) {
    return <p className="text-sm text-muted-foreground">No data available.</p>;
  }

  return (
    <div className="space-y-3">
      {items.map((item) => (
        <div key={item.label}>
          <div className="mb-1 flex items-center justify-between gap-3 text-sm">
            <span className="truncate font-medium">{item.label}</span>
            <span className="text-muted-foreground">{formatNumber(item.value)}</span>
          </div>
          <Progress value={(item.value / max) * 100} />
        </div>
      ))}
    </div>
  );
}

export function DashboardView({ overview }: DashboardViewProps) {
  const trendData = mergeTrendData(overview);
  const statusData = overview.distributions.status.map((item, index) => ({
    ...item,
    color: chartColors[index % chartColors.length],
  }));
  const sourceData = overview.distributions.responseSources.map((item, index) => ({
    name: item.label,
    turns: item.value,
    fill: chartColors[index % chartColors.length],
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-2xl font-bold tracking-normal">Dashboard</h1>
        <p className="text-sm text-muted-foreground">Live conversation volume, sources, and cache coverage.</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <MetricCard label="Active Users" value={formatNumber(overview.kpis.activeUsers)} icon={Users} />
        <MetricCard label="Active Sessions" value={formatNumber(overview.kpis.activeSessions)} icon={Activity} />
        <MetricCard label="Total Chats" value={formatNumber(overview.kpis.totalChats)} icon={MessageSquare} />
        <MetricCard label="Web Search" value={formatPercent(overview.kpis.webSearchRate)} icon={Search} />
        <MetricCard label="Cache Hits" value={formatPercent(overview.kpis.cacheHitRate)} icon={DatabaseZap} />
      </div>

      <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Traffic</CardTitle>
          </CardHeader>
          <CardContent className="h-[320px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trendData} margin={{ left: 0, right: 8, top: 8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="day" tickLine={false} axisLine={false} tick={{ fontSize: 12 }} />
                <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12 }} width={42} />
                <Tooltip />
                <Line type="monotone" dataKey="chats" stroke="#2563eb" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="turns" stroke="#0f9f7a" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="messages" stroke="#64748b" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Status</CardTitle>
          </CardHeader>
          <CardContent className="h-[320px]">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={statusData} dataKey="value" nameKey="label" innerRadius={58} outerRadius={92} paddingAngle={2}>
                  {statusData.map((entry) => (
                    <Cell key={entry.label} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Response Sources</CardTitle>
          </CardHeader>
          <CardContent className="h-[280px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={sourceData} layout="vertical" margin={{ left: 16, right: 8 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e2e8f0" />
                <XAxis type="number" tickLine={false} axisLine={false} tick={{ fontSize: 12 }} />
                <YAxis dataKey="name" type="category" tickLine={false} axisLine={false} tick={{ fontSize: 12 }} width={120} />
                <Tooltip />
                <Bar dataKey="turns" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Cache Coverage</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>Semantic cache</span>
                <span className="text-muted-foreground">{formatPercent(overview.kpis.semanticCacheRate)}</span>
              </div>
              <Progress value={overview.kpis.semanticCacheRate} />
            </div>
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>Small-talk cache</span>
                <span className="text-muted-foreground">{formatPercent(overview.kpis.smallTalkCacheRate)}</span>
              </div>
              <Progress value={overview.kpis.smallTalkCacheRate} />
            </div>
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>KB usage</span>
                <span className="text-muted-foreground">{formatPercent(overview.kpis.kbHitRate)}</span>
              </div>
              <Progress value={overview.kpis.kbHitRate} />
            </div>
            <Badge variant="secondary">Avg turn {formatDuration(overview.kpis.avgTurnProcessingSeconds)}</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>App Versions</CardTitle>
          </CardHeader>
          <CardContent>
            <DistributionRows items={overview.distributions.appVersions} />
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Operating Systems</CardTitle>
          </CardHeader>
          <CardContent>
            <DistributionRows items={overview.distributions.os} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Session Status</CardTitle>
          </CardHeader>
          <CardContent>
            <DistributionRows items={overview.distributions.status} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
