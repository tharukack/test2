"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode, Suspense } from "react";
import { LayoutDashboard, LogOut, Menu, MessageSquare, Users } from "lucide-react";

import { OpenAICostSidebarSection } from "@/components/OpenAICostSidebarSection";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

type AppShellProps = {
  username: string;
  children: ReactNode;
};

const navItems = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/chats", label: "Chats", icon: MessageSquare },
  { href: "/users", label: "Users", icon: Users },
];

function NavContent() {
  const pathname = usePathname();

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center gap-3 px-4">
        <div className="grid h-9 w-9 place-items-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
          B
        </div>
        <div>
          <p className="text-sm font-bold">Bugsy</p>
          <p className="text-xs text-muted-foreground">Insights</p>
        </div>
      </div>

      <ScrollArea className="flex-1 px-3">
        <nav className="grid gap-1 py-2">
          {navItems.map((item) => {
            const active = pathname === item.href || (item.href !== "/" && pathname?.startsWith(`${item.href}/`));
            const Icon = item.icon;

            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground",
                  active && "bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground",
                )}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>
        <Suspense fallback={null}>
          <OpenAICostSidebarSection className="-mx-3 mt-2" />
        </Suspense>
      </ScrollArea>

      <div className="border-t p-3">
        <form action="/api/logout" method="post">
          <Button type="submit" variant="ghost" className="w-full justify-start">
            <LogOut className="h-4 w-4" />
            Log out
          </Button>
        </form>
      </div>
    </div>
  );
}

export function AppShell({ username, children }: AppShellProps) {
  return (
    <div className="min-h-screen bg-background">
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 border-r bg-card lg:block">
        <NavContent />
      </aside>

      <div className="lg:pl-64">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-background/85 px-4 backdrop-blur lg:px-6">
          <div className="flex items-center gap-3">
            <Sheet>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open navigation">
                  <Menu className="h-5 w-5" />
                </Button>
              </SheetTrigger>
              <SheetContent side="left" className="p-0">
                <NavContent />
              </SheetContent>
            </Sheet>
            <div>
              <p className="text-sm font-semibold">Bugsy Control</p>
              <p className="text-xs text-muted-foreground">Conversation analytics</p>
            </div>
          </div>

          <div className="rounded-md border bg-card px-3 py-1.5 text-sm font-medium text-muted-foreground">
            {username}
          </div>
        </header>

        <main className="mx-auto max-w-[1680px] p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
