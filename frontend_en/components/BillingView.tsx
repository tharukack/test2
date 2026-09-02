"use client";

import Link from "next/link";
import { useState } from "react";
import { Banknote, Brain, BrainCircuit, CreditCard, Gauge, Search, Zap } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { formatNumber, formatPercent } from "@/lib/format";
import {
  calculateOpenAiCost,
  formatTokenCount,
  formatUsd,
  MODEL_PRICING_OPTIONS,
  PricingModelId,
  WEB_SEARCH_PRICE_PER_1000_CALLS,
} from "@/lib/openai-cost";
import { toSearchParams } from "@/lib/filters";
import { DashboardFilters, DashboardOverview } from "@/lib/types";
import { cn } from "@/lib/utils";

type BillingViewProps = {
  overview: DashboardOverview;
  filters: DashboardFilters;
};

const timeRangeOptions: Array<{ label: string; value: DashboardFilters["timeRange"] }> = [
  { label: "All", value: "all" },
  { label: "Last hour", value: "last_hour" },
  { label: "3 hours", value: "last_3_hours" },
  { label: "6 hours", value: "last_6_hours" },
  { label: "12 hours", value: "last_12_hours" },
  { label: "Day", value: "last_day" },
  { label: "3 days", value: "last_3_days" },
  { label: "Week", value: "last_week" },
  { label: "2 weeks", value: "last_two_weeks" },
  { label: "Month", value: "last_month" },
  { label: "3 months", value: "last_three_months" },
  { label: "Year", value: "last_year" },
];

function billingRangeHref(filters: DashboardFilters, timeRange: DashboardFilters["timeRange"]) {
  if (timeRange === "all") {
    return "/billing";
  }

  return `/billing?${toSearchParams({ ...filters, timeRange, page: 1 })}`;
}

function CostCard({
  label,
  value,
  detail,
  icon: Icon,
}: {
  label: string;
  value: string;
  detail: string;
  icon: typeof CreditCard;
}) {
  return (
    <Card>
      <CardContent className="flex min-h-[132px] items-start justify-between p-5">
        <div>
          <p className="text-sm text-muted-foreground">{label}</p>
          <p className="mt-2 text-2xl font-bold">{value}</p>
          <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
        </div>
        <div className="grid h-10 w-10 shrink-0 place-items-center rounded-md bg-primary/10 text-primary">
          <Icon className="h-5 w-5" />
        </div>
      </CardContent>
    </Card>
  );
}

function DetailRow({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b py-3 last:border-b-0">
      <div>
        <p className="text-sm font-medium">{label}</p>
        <p className="text-xs text-muted-foreground">{detail}</p>
      </div>
      <p className="text-sm font-semibold">{value}</p>
    </div>
  );
}

function BillingDateFilter({ filters }: { filters: DashboardFilters }) {
  return (
    <Card>
      <CardContent className="p-5">
        <form className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto_auto]" method="get">
          <div className="space-y-2">
            <Label htmlFor="billing-from">From</Label>
            <Input id="billing-from" name="from" type="date" defaultValue={filters.from} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="billing-to">To</Label>
            <Input id="billing-to" name="to" type="date" defaultValue={filters.to} />
          </div>
          <div className="flex items-end">
            <Button type="submit">Apply dates</Button>
          </div>
          <div className="flex items-end">
            <Button asChild variant="outline">
              <Link href="/billing">Reset</Link>
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function BillingView({ overview, filters }: BillingViewProps) {
  const [pricingModelId, setPricingModelId] = useState<PricingModelId>("gpt-4.1-mini");
  const kpis = overview.kpis;
  const estimate = calculateOpenAiCost(kpis, pricingModelId);
  const promptCacheRate = kpis.openAiPromptTokens
    ? (kpis.openAiCachedPromptTokens / kpis.openAiPromptTokens) * 100
    : 0;
  const uncachedInputRate = kpis.openAiPromptTokens
    ? (estimate.uncachedInputTokens / kpis.openAiPromptTokens) * 100
    : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
        <div className="flex flex-col gap-2">
          <h1 className="text-2xl font-bold tracking-normal">Billing</h1>
          <p className="text-sm text-muted-foreground">
            Estimate conversation and long-term-memory OpenAI cost from recorded token usage.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {timeRangeOptions.map((option) => {
            const active = filters.timeRange === option.value;
            return (
              <Button
                key={option.value}
                asChild
                size="sm"
                variant={active ? "default" : "outline"}
                className={cn("h-8 px-3", active && "pointer-events-none")}
              >
                <Link href={billingRangeHref(filters, option.value)}>{option.label}</Link>
              </Button>
            );
          })}
        </div>
      </div>

      <BillingDateFilter filters={filters} />

      <Card>
        <CardHeader className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <CreditCard className="h-5 w-5 text-primary" />
              OpenAI Cost Estimate
            </CardTitle>
            <CardDescription>
              USD estimate for the current time range. Long-term memory is system-wide and is not
              narrowed by patient or session filters. This is not an OpenAI invoice.
            </CardDescription>
          </div>
          <Select
            className="h-9 min-w-[190px] lg:w-[240px]"
            value={pricingModelId}
            onChange={(event) => setPricingModelId(event.currentTarget.value as PricingModelId)}
          >
            {MODEL_PRICING_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </Select>
        </CardHeader>
        <CardContent>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
            <CostCard
              label="Estimated total"
              value={formatUsd(estimate.estimatedCost)}
              detail={`${formatTokenCount(
                kpis.openAiTotalTokens + (kpis.longTermMemoryTotalTokens ?? 0),
              )} conversation + memory tokens, plus tools`}
              icon={Banknote}
            />
            <CostCard
              label="Uncached input"
              value={formatUsd(estimate.uncachedInputCost)}
              detail={`${formatTokenCount(estimate.uncachedInputTokens)} tokens at ${formatUsd(estimate.pricingModel.input)} / 1M`}
              icon={Brain}
            />
            <CostCard
              label="Cached input"
              value={formatUsd(estimate.cachedInputCost)}
              detail={`${formatTokenCount(kpis.openAiCachedPromptTokens)} tokens at ${formatUsd(estimate.pricingModel.cachedInput)} / 1M`}
              icon={Zap}
            />
            <CostCard
              label="Output"
              value={formatUsd(estimate.outputCost)}
              detail={`${formatTokenCount(kpis.openAiCompletionTokens)} tokens at ${formatUsd(estimate.pricingModel.output)} / 1M`}
              icon={Gauge}
            />
            <CostCard
              label="Web search"
              value={formatUsd(estimate.webSearchCost)}
              detail={`${formatNumber(kpis.webSearchTurns)} calls at ${formatUsd(WEB_SEARCH_PRICE_PER_1000_CALLS)} / 1K`}
              icon={Search}
            />
            <CostCard
              label="Long-term memory"
              value={
                estimate.longTermMemoryMetricsAvailable
                  ? formatUsd(estimate.longTermMemoryCost)
                  : "Unavailable"
              }
              detail={
                estimate.longTermMemoryMetricsAvailable
                  ? `${formatTokenCount(kpis.longTermMemoryTotalTokens ?? 0)} system-wide tokens · ${estimate.pricingModel.label}`
                  : "Prometheus memory-token metrics are unavailable"
              }
              icon={BrainCircuit}
            />
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-[1.2fr_0.8fr]">
        <Card>
          <CardHeader>
            <CardTitle>Usage Detail</CardTitle>
            <CardDescription>Token and tool usage included in the estimate.</CardDescription>
          </CardHeader>
          <CardContent>
            <DetailRow
              label="Total OpenAI tokens"
              value={formatTokenCount(kpis.openAiTotalTokens)}
              detail="Input plus output tokens recorded on conversation turns."
            />
            <DetailRow
              label="Input tokens"
              value={formatTokenCount(kpis.openAiPromptTokens)}
              detail="All prompt/input tokens before cache discounting."
            />
            <DetailRow
              label="Cached input tokens"
              value={formatTokenCount(kpis.openAiCachedPromptTokens)}
              detail={`${formatPercent(promptCacheRate)} of input tokens were cached.`}
            />
            <DetailRow
              label="Uncached input tokens"
              value={formatTokenCount(estimate.uncachedInputTokens)}
              detail={`${formatPercent(uncachedInputRate)} of input tokens used standard input pricing.`}
            />
            <DetailRow
              label="Output tokens"
              value={formatTokenCount(kpis.openAiCompletionTokens)}
              detail="Completion/output tokens recorded from OpenAI responses."
            />
            <DetailRow
              label="Reasoning tokens"
              value={formatTokenCount(kpis.openAiReasoningTokens)}
              detail="Included where OpenAI usage returns reasoning token details."
            />
            <DetailRow
              label="Web-search turns"
              value={formatNumber(kpis.webSearchTurns)}
              detail="Estimated as one web-search tool call per web-search response turn."
            />
            <DetailRow
              label="Long-term-memory tokens"
              value={
                estimate.longTermMemoryMetricsAvailable
                  ? formatTokenCount(kpis.longTermMemoryTotalTokens ?? 0)
                  : "Unavailable"
              }
              detail={
                estimate.longTermMemoryMetricsAvailable
                  ? `${formatTokenCount(estimate.longTermMemoryInputTokens)} input (${formatTokenCount(
                      estimate.longTermMemoryCachedInputTokens,
                    )} cached) + ${formatTokenCount(estimate.longTermMemoryOutputTokens)} output. System-wide for this time range.`
                  : "Prometheus did not return the Hindsight token counters."
              }
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Cache Analysis</CardTitle>
            <CardDescription>Prompt cache effect on the selected model estimate.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>Prompt cache hit rate</span>
                <span className="text-muted-foreground">{formatPercent(promptCacheRate)}</span>
              </div>
              <Progress value={promptCacheRate} />
            </div>
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>Uncached input rate</span>
                <span className="text-muted-foreground">{formatPercent(uncachedInputRate)}</span>
              </div>
              <Progress value={uncachedInputRate} />
            </div>
            <div className="rounded-md border bg-background p-4">
              <p className="text-sm text-muted-foreground">Estimated cache saving</p>
              <p className="mt-2 text-2xl font-bold">{formatUsd(estimate.cacheSavings)}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Compared with pricing all cached input tokens as uncached input.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Badge variant="secondary">Model {estimate.pricingModel.label}</Badge>
              <Badge variant="outline">Estimate only</Badge>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
