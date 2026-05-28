import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";

type DistributionItem = {
  label: string;
  value: number;
};

type DistributionListProps = {
  title: string;
  items: DistributionItem[];
};

export function DistributionList({ title, items }: DistributionListProps) {
  const max = Math.max(...items.map((item) => item.value), 1);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">No matching records.</p>
        ) : (
          items.map((item) => (
            <div key={item.label}>
              <div className="mb-1 flex justify-between gap-3 text-sm">
                <span className="truncate font-medium">{item.label}</span>
                <strong>{item.value}</strong>
              </div>
              <Progress value={(item.value / max) * 100} />
            </div>
          ))
        )}
      </CardContent>
    </Card>
  );
}
