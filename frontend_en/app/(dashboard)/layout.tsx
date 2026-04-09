import { AppShell } from "@/components/AppShell";
import { requireAuthenticatedUser } from "@/lib/auth";

export default async function DashboardLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const username = await requireAuthenticatedUser();

  return <AppShell username={username}>{children}</AppShell>;
}
