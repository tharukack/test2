"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode, useState } from "react";
import {
  AppShell as MantineAppShell,
  Box,
  Burger,
  Button,
  Group,
  Paper,
  Stack,
  Text,
  UnstyledButton,
} from "@mantine/core";

type AppShellProps = {
  username: string;
  children: ReactNode;
};

function DashboardIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="3" y="3" width="8" height="8" rx="2" fill="currentColor" opacity="0.9" />
      <rect x="13" y="3" width="8" height="5" rx="2" fill="currentColor" opacity="0.6" />
      <rect x="13" y="10" width="8" height="11" rx="2" fill="currentColor" opacity="0.9" />
      <rect x="3" y="13" width="8" height="8" rx="2" fill="currentColor" opacity="0.6" />
    </svg>
  );
}

function ChatsIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M6 7.5C6 5.567 7.567 4 9.5 4h8C19.433 4 21 5.567 21 7.5v5C21 14.433 19.433 16 17.5 16H12l-4.5 4v-4H9.5C7.567 16 6 14.433 6 12.5v-5Z"
        fill="currentColor"
        opacity="0.9"
      />
      <path
        d="M3 8.5C3 7.12 4.12 6 5.5 6v6.5C5.5 15.538 7.962 18 11 18h.5V20H8l-3 2.5V8.5Z"
        fill="currentColor"
        opacity="0.5"
      />
    </svg>
  );
}

function UsersIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="9" cy="9" r="3.2" fill="currentColor" opacity="0.9" />
      <circle cx="17.2" cy="10.2" r="2.6" fill="currentColor" opacity="0.55" />
      <path d="M4.2 18.2c.8-2.6 3-4.2 5.8-4.2s5 1.6 5.8 4.2" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <path d="M14.8 18.2c.4-1.8 1.8-3 3.8-3 1.1 0 2 .3 2.8 1" stroke="currentColor" strokeWidth="2" strokeLinecap="round" opacity="0.55" />
    </svg>
  );
}

const navItems = [
  { href: "/", label: "Dashboard", icon: <DashboardIcon /> },
  { href: "/chats", label: "Chats", icon: <ChatsIcon /> },
  { href: "/users", label: "Users", icon: <UsersIcon /> },
];

export function AppShell({ username, children }: AppShellProps) {
  const pathname = usePathname();
  const [mobileOpened, setMobileOpened] = useState(false);
  const [collapsedDesktop, setCollapsedDesktop] = useState(false);

  return (
    <MantineAppShell
      header={{ height: 64 }}
      navbar={{
        width: collapsedDesktop ? 92 : 280,
        breakpoint: "md",
        collapsed: {
          mobile: !mobileOpened,
          desktop: false,
        },
      }}
      padding="md"
      styles={{
        main: {
          background: "transparent",
        },
        header: {
          background: "rgba(251, 253, 255, 0.76)",
          backdropFilter: "blur(20px)",
          borderBottom: "1px solid rgba(183, 192, 211, 0.55)",
        },
        navbar: {
          background: "transparent",
          borderRight: "none",
        },
      }}
    >
      <MantineAppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Group gap="xs">
            <Burger opened={mobileOpened} onClick={() => setMobileOpened((v) => !v)} hiddenFrom="md" size="sm" />
            <Burger
              opened={!collapsedDesktop}
              onClick={() => setCollapsedDesktop((v) => !v)}
              visibleFrom="md"
              size="sm"
            />
            <Group gap={10}>
              <Box
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: 10,
                  background: "linear-gradient(135deg, #2c8dff 0%, #00c18a 100%)",
                  boxShadow: "0 10px 24px rgba(44, 141, 255, 0.28)",
                }}
              />
              <Box visibleFrom="sm">
                <Text fw={800}>Bugsy Control</Text>
              </Box>
            </Group>
          </Group>

          <Group gap="sm">
            <Paper
              radius="xl"
              px="md"
              py={6}
              bg="rgba(255,255,255,0.7)"
              style={{ backdropFilter: "blur(16px)" }}
            >
              <Text size="sm" fw={600}>
                {username}
              </Text>
            </Paper>
          </Group>
        </Group>
      </MantineAppShell.Header>

      <MantineAppShell.Navbar p="md">
        <Paper
          radius="28px"
          p="sm"
          h="calc(100vh - 96px)"
          bg="rgba(255,255,255,0.74)"
          shadow="sm"
          style={{
            backdropFilter: "blur(24px)",
            border: "1px solid rgba(183, 192, 211, 0.45)",
          }}
        >
          <Stack justify="space-between" h="100%">
            <Stack gap="xs">
              <Box px={collapsedDesktop ? 0 : "xs"} py="xs">
                <Text fw={800} size={collapsedDesktop ? "sm" : "lg"} ta={collapsedDesktop ? "center" : "left"}>
                  {collapsedDesktop ? "B" : "Bugsy"}
                </Text>
              </Box>

              {navItems.map((item) => {
                const active = pathname === item.href || pathname?.startsWith(`${item.href}/`);
                return (
                  <UnstyledButton
                    key={item.href}
                    component={Link}
                    href={item.href}
                    onClick={() => setMobileOpened(false)}
                    style={{
                      padding: collapsedDesktop ? "12px 0" : "12px 14px",
                      borderRadius: 18,
                      background: active
                        ? "linear-gradient(135deg, rgba(44,141,255,0.14), rgba(0,193,138,0.14))"
                        : "transparent",
                      border: active ? "1px solid rgba(44,141,255,0.22)" : "1px solid transparent",
                    }}
                  >
                    <Group gap={collapsedDesktop ? 0 : 10} justify={collapsedDesktop ? "center" : "flex-start"}>
                      <Box
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          color: active ? "#0c6acb" : "#40536c",
                        }}
                      >
                        {item.icon}
                      </Box>
                      {!collapsedDesktop ? (
                        <Text fw={700} size="sm">
                          {item.label}
                        </Text>
                      ) : null}
                    </Group>
                  </UnstyledButton>
                );
              })}
            </Stack>

            <Stack gap="sm">
              <form action="/api/logout" method="post">
                <Button type="submit" variant="light" fullWidth size="sm">
                  {collapsedDesktop ? "Out" : "Log out"}
                </Button>
              </form>
            </Stack>
          </Stack>
        </Paper>
      </MantineAppShell.Navbar>

      <MantineAppShell.Main>{children}</MantineAppShell.Main>
    </MantineAppShell>
  );
}
