"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { CreditCard } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import { formatNumber } from "@/lib/format";
import {
  calculateOpenAiCost,
  formatTokenCount,
  formatUsd,
  MODEL_PRICING_OPTIONS,
  PricingModelId,
  WEB_SEARCH_PRICE_PER_1000_CALLS,
} from "@/lib/openai-cost";
import { DashboardOverview } from "@/lib/types";
import { cn } from "@/lib/utils";

type CostPayload = {
  kpis: DashboardOverview["kpis"];
};

const DEFAULT_MODEL_ID: PricingModelId = "gpt-4.1-mini";
const STORAGE_KEY = "bugsy-openai-cost-model";

function isPricingModelId(value: string): value is PricingModelId {
  return MODEL_PRICING_OPTIONS.some((option) => option.id === value);
}

function CostLine({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="truncate">{label}</span>
      <span className="font-medium text-foreground">{value}</span>
    </div>
  );
}

export function OpenAICostSidebarSection({ className }: { className?: string }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const queryString = searchParams.toString();
  const [pricingModelId, setPricingModelId] = useState<PricingModelId>(DEFAULT_MODEL_ID);
  const [kpis, setKpis] = useState<DashboardOverview["kpis"] | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    const storedValue = window.localStorage.getItem(STORAGE_KEY);
    if (storedValue && isPricingModelId(storedValue)) {
      setPricingModelId(storedValue);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const url = `/api/openai-cost${queryString ? `?${queryString}` : ""}`;

    setStatus("loading");
    fetch(url, { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error("Could not load cost estimate");
        }
        return response.json() as Promise<CostPayload>;
      })
      .then((payload) => {
        setKpis(payload.kpis);
        setStatus("ready");
      })
      .catch((error) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        setStatus("error");
      });

    return () => controller.abort();
  }, [pathname, queryString]);

  const estimate = useMemo(
    () => (kpis ? calculateOpenAiCost(kpis, pricingModelId) : null),
    [kpis, pricingModelId],
  );

  function updatePricingModel(value: string) {
    if (!isPricingModelId(value)) {
      return;
    }
    setPricingModelId(value);
    window.localStorage.setItem(STORAGE_KEY, value);
  }

  return (
    <section className={cn("border-t px-3 py-4", className)}>
      <div className="mb-3 flex items-center gap-2 px-1">
        <CreditCard className="h-4 w-4 text-primary" />
        <div>
          <p className="text-xs font-semibold uppercase text-muted-foreground">Billing</p>
          <p className="text-sm font-semibold">OpenAI estimate</p>
        </div>
      </div>

      <div className="space-y-3 rounded-md border bg-background p-3">
        <Select
          aria-label="Pricing model"
          className="h-8 text-xs"
          value={pricingModelId}
          onChange={(event) => updatePricingModel(event.currentTarget.value)}
        >
          {MODEL_PRICING_OPTIONS.map((option) => (
            <option key={option.id} value={option.id}>
              {option.label}
            </option>
          ))}
        </Select>

        {status === "error" ? (
          <p className="text-xs text-destructive">Cost estimate unavailable.</p>
        ) : null}

        {status === "loading" && !estimate ? (
          <p className="text-xs text-muted-foreground">Loading estimate...</p>
        ) : null}

        {estimate && kpis ? (
          <>
            <div>
              <p className="text-xs text-muted-foreground">Estimated total</p>
              <p className="mt-1 text-2xl font-bold">{formatUsd(estimate.estimatedCost)}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {formatTokenCount(kpis.openAiTotalTokens)} tokens + tools
              </p>
            </div>

            <div className="space-y-1.5 text-xs text-muted-foreground">
              <CostLine label="Uncached input" value={formatUsd(estimate.uncachedInputCost)} />
              <CostLine label="Cached input" value={formatUsd(estimate.cachedInputCost)} />
              <CostLine label="Output" value={formatUsd(estimate.outputCost)} />
              <CostLine label="Web search" value={formatUsd(estimate.webSearchCost)} />
            </div>

            <div className="space-y-1.5 text-xs text-muted-foreground">
              <CostLine label="Input tokens" value={formatTokenCount(kpis.openAiPromptTokens)} />
              <CostLine label="Cached tokens" value={formatTokenCount(kpis.openAiCachedPromptTokens)} />
              <CostLine label="Output tokens" value={formatTokenCount(kpis.openAiCompletionTokens)} />
              <CostLine label="Web calls" value={formatNumber(kpis.webSearchTurns)} />
            </div>

            <div className="flex flex-wrap gap-1.5">
              <Badge variant="success">Saved {formatUsd(estimate.cacheSavings)}</Badge>
              <Badge variant="outline">{formatUsd(WEB_SEARCH_PRICE_PER_1000_CALLS)} / 1K search</Badge>
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}
