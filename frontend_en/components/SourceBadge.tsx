import { Badge } from "@/components/ui/badge";

type SourceBadgeProps = {
  source: string | null;
};

function labelSource(source: string | null) {
  if (!source) {
    return "unknown";
  }
  return source.replaceAll("_", " ");
}

export function SourceBadge({ source }: SourceBadgeProps) {
  const normalized = source ?? "";
  const variant =
    normalized.includes("cache")
      ? "success"
      : normalized.includes("web")
        ? "warning"
        : normalized.includes("llm") || normalized.includes("openai")
          ? "default"
          : "secondary";

  return <Badge variant={variant}>{labelSource(source)}</Badge>;
}
